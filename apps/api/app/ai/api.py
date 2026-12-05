import json
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError
from sqlalchemy import select, update

from app.ai.adapters import adapter
from app.ai.crypto import decrypt, encrypt
from app.ai.gateway import AIGateway
from app.ai.models import AIConfiguration, AIProviderPolicy
from app.ai.schemas import ENDPOINTS, ConfigurationInput, Invocation, Message, PolicyInput
from app.ai.transport import AIError, ProviderTransport, endpoint, get_transport
from app.audit import record_audit
from app.dependencies import DB, RATE_SCRIPT, Auth, Config, RedisDep
from app.permissions import require_permission

router = APIRouter(prefix="/api/v1/ai", tags=["BYOK AI"])
Transport = Annotated[ProviderTransport, Depends(get_transport)]


def describe(row: AIConfiguration) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "provider": row.provider,
        "endpoint": row.endpoint,
        "model": row.model,
        "enabled": row.enabled,
        "is_default": row.is_default,
        "has_credential": True,
        "created_at": row.created_at.isoformat(),
    }


def own(db: DB, auth: Auth, config_id: uuid.UUID) -> AIConfiguration:
    row = db.scalar(
        select(AIConfiguration).where(
            AIConfiguration.id == config_id, AIConfiguration.user_id == auth.user.id
        )
    )
    if row is None:
        raise HTTPException(404, "AI 配置不存在")
    return row


def allowed(db: DB, provider: str) -> None:
    if not db.scalar(select(AIProviderPolicy.allowed).where(AIProviderPolicy.provider == provider)):
        raise HTTPException(403, "站点已停用此 AI Provider，请选择其他配置")


@router.get("/providers")
def providers(auth: Auth, db: DB, settings: Config) -> dict[str, Any]:
    policies = {p.provider: p.allowed for p in db.scalars(select(AIProviderPolicy))}
    return {
        "items": [
            {
                "provider": p,
                "endpoint": url,
                "allowed": policies.get(p, False),
                "supports_embedding": p not in {"anthropic", "deepseek"},
            }
            for p, url in ENDPOINTS.items()
        ],
        "encryption_ready": bool(settings.ai_encryption_key.get_secret_value()),
    }


@router.put("/providers")
def set_providers(data: PolicyInput, auth: Auth, db: DB, request: Request) -> dict[str, list[str]]:
    require_permission(db, auth.user.id, "system.manage")
    for policy in db.scalars(select(AIProviderPolicy)):
        policy.allowed = policy.provider in data.allowed
    record_audit(
        db,
        auth.user.id,
        "ai.providers.update",
        "providers",
        request.state.request_id,
        {"allowed": sorted(set(data.allowed))},
    )
    return {"allowed": sorted(set(data.allowed))}


@router.get("/configurations")
def configurations(auth: Auth, db: DB) -> dict[str, Any]:
    return {
        "items": [
            describe(row)
            for row in db.scalars(
                select(AIConfiguration)
                .where(AIConfiguration.user_id == auth.user.id)
                .order_by(AIConfiguration.created_at, AIConfiguration.id)
            )
        ]
    }


@router.get("/configurations/{config_id}")
def configuration(config_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    return describe(own(db, auth, config_id))


def save(
    data: ConfigurationInput,
    row: AIConfiguration,
    db: DB,
    auth: Auth,
    settings: Config,
    request: Request,
    *,
    new: bool,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "ai.use")
    allowed(db, data.provider)
    try:
        target = endpoint(data.endpoint, data.provider)
    except AIError:
        raise HTTPException(
            422,
            "Endpoint 无效；官方 Provider 使用官方地址，自定义服务仅支持公共 HTTPS 地址和 443 端口",
        ) from None
    if not new and (row.provider != data.provider or row.endpoint != target) and not data.api_key:
        raise HTTPException(422, "更换 Provider 或 Endpoint 必须重新输入 Key")
    key = data.api_key if data.api_key else (None if new else decrypt(row, settings))
    if key is None:
        raise HTTPException(422, "请提供自己的 API Key")
    if any(key.get_secret_value() in v for v in (target, data.model)):
        raise HTTPException(422, "公开配置字段不能包含凭证")
    if data.is_default:
        db.execute(
            update(AIConfiguration)
            .where(AIConfiguration.user_id == auth.user.id)
            .values(is_default=False)
        )
        db.flush()
    row.provider, row.endpoint, row.model = data.provider, target, data.model
    row.enabled, row.is_default = data.enabled, data.is_default
    if new or data.api_key:
        row.credential = encrypt(row, key, settings)
    db.add(row)
    db.flush()
    record_audit(
        db,
        auth.user.id,
        "ai.configuration.create" if new else "ai.configuration.update",
        str(row.id),
        request.state.request_id,
        {"provider": row.provider, "credential_replaced": bool(data.api_key)},
    )
    return describe(row)


@router.post("/configurations", status_code=201)
def create(
    data: ConfigurationInput, auth: Auth, db: DB, settings: Config, request: Request
) -> dict[str, Any]:
    ids = db.scalars(
        select(AIConfiguration.id).where(AIConfiguration.user_id == auth.user.id)
    ).all()
    if len(ids) >= 10:
        raise HTTPException(409, "最多保存 10 个 AI 配置")
    row = AIConfiguration(id=uuid.uuid4(), user_id=auth.user.id)
    return save(data, row, db, auth, settings, request, new=True)


@router.put("/configurations/{config_id}")
def edit(
    config_id: uuid.UUID,
    data: ConfigurationInput,
    auth: Auth,
    db: DB,
    settings: Config,
    request: Request,
) -> dict[str, Any]:
    return save(data, own(db, auth, config_id), db, auth, settings, request, new=False)


@router.delete("/configurations/{config_id}", status_code=204)
def remove(config_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> None:
    # Users may remove their credential even after ai.use or a provider is disabled.
    row = own(db, auth, config_id)
    db.delete(row)
    record_audit(db, auth.user.id, "ai.configuration.delete", str(row.id), request.state.request_id)


def prepare(
    data: Invocation,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    transport: ProviderTransport,
    request: Request,
) -> AIGateway:
    require_permission(db, auth.user.id, "ai.use")
    row: AIConfiguration | None
    if data.config_id:
        row = own(db, auth, data.config_id)
    else:
        row = db.scalar(
            select(AIConfiguration).where(
                AIConfiguration.user_id == auth.user.id, AIConfiguration.is_default.is_(True)
            )
        )
        if row is None:
            raise HTTPException(409, "请先在 AI 设置中配置自己的 API，并选择一个默认配置")
    if not row.enabled:
        raise HTTPException(409, "AI 配置已停用")
    allowed(db, row.provider)
    try:
        count = int(cast(str, redis.eval(RATE_SCRIPT, 1, f"ai:requests:{auth.user.id}", 60)))
        if count > 20:
            raise HTTPException(429, "AI 请求过于频繁，请稍后重试")
    except RedisError:
        raise HTTPException(503, "AI 限流服务暂时不可用") from None
    key = decrypt(row, settings)
    gateway = AIGateway(
        adapter(row.provider, endpoint(row.endpoint, row.provider), key, transport),
        row.model,
        key,
        settings.ai_timeout_seconds,
    )
    record_audit(
        db,
        auth.user.id,
        "ai.request",
        str(row.id),
        request.state.request_id,
        {"operation": data.operation},
    )
    db.commit()  # No global permission lock or open transaction during provider I/O.
    return gateway


@router.post("/invoke")
async def invoke(
    data: Invocation,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    transport: Transport,
    request: Request,
) -> dict[str, object]:
    gateway = prepare(data, auth, db, settings, redis, transport, request)
    try:
        return await gateway.run(data)
    except AIError as error:
        raise HTTPException(
            502, f"AI 请求失败（{error.code}），请检查模型、Key、额度或稍后重试"
        ) from None


@router.post("/configurations/{config_id}/test")
async def test_connection(
    config_id: uuid.UUID,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    transport: Transport,
    request: Request,
) -> dict[str, bool]:
    data = Invocation(
        config_id=config_id, messages=[Message(role="user", content="Reply OK.")], max_tokens=64
    )
    await invoke(data, auth, db, settings, redis, transport, request)
    return {"ok": True}


@router.post("/stream")
async def stream(
    data: Invocation,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    transport: Transport,
    request: Request,
) -> StreamingResponse:
    if data.operation == "embedding":
        raise HTTPException(422, "Embedding 不支持流式输出")
    gateway = prepare(data, auth, db, settings, redis, transport, request)

    async def events() -> AsyncIterator[str]:
        try:
            async with aclosing(gateway.stream_chat(data)) as source:
                async for part in source:
                    if await request.is_disconnected():
                        return
                    yield (
                        "data: "
                        + json.dumps({"type": "delta", "text": part}, ensure_ascii=False)
                        + "\n\n"
                    )
            yield 'data: {"type":"done"}\n\n'
        except AIError as error:
            yield "data: " + json.dumps({"type": "error", "code": error.code}) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )
