import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing, suppress
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Annotated, Any, cast

from anyio import CancelScope, create_task_group
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from app.ai.api import Transport, allowed, own, prepare
from app.ai.crypto import decrypt
from app.ai.gateway import AIGateway
from app.ai.schemas import Invocation
from app.ai.transport import AIError
from app.ai_reading.context import build_context
from app.ai_reading.models import Conversation, ReadingTurn
from app.ai_reading.schemas import ReadingRequest
from app.audit import record_audit
from app.db import get_engine
from app.dependencies import DB, Auth, Config, RedisDep, authenticate_session
from app.permissions import require_permission
from app.reader.service import readable
from app.research.embedding import EmbeddingError
from app.research.limits import limit_retrieval
from app.research.rag import INSUFFICIENT, build_research, evidence_visible, validate_answer

router = APIRouter(prefix="/api/v1", tags=["AI reading"])
ACTIVE = ("QUEUED", "RUNNING")


class ReadingResponse(StreamingResponse):
    """Listen for disconnects even while a provider is silent (including ASGI >=2.4)."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            async with create_task_group() as group:

                async def send_stream() -> None:
                    try:
                        await self.stream_response(send)
                    except OSError:
                        pass  # A disconnected socket must still close the upstream generator.
                    finally:
                        group.cancel_scope.cancel()

                group.start_soon(send_stream)
                await self.listen_for_disconnect(receive)
                group.cancel_scope.cancel()
        finally:
            with CancelScope(shield=True):
                await cast(AsyncGenerator[str, None], self.body_iterator).aclose()


def session_factory() -> Callable[[], Session]:
    return lambda: Session(get_engine())


Factory = Annotated[Callable[[], Session], Depends(session_factory)]


def own_conversation(db: Session, auth: Auth, conversation_id: uuid.UUID) -> Conversation:
    row = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == auth.user.id
        )
    )
    if not row:
        raise HTTPException(404, "对话不存在")
    if row.document_id:
        readable(db, row.document_id, auth.user)
    else:
        require_permission(db, auth.user.id, "document.view")
    return row


def expire(db: Session, conversation_id: uuid.UUID) -> None:
    db.execute(
        update(ReadingTurn)
        .where(
            ReadingTurn.conversation_id == conversation_id,
            ReadingTurn.status.in_(ACTIVE),
            ReadingTurn.deadline < datetime.now(UTC),
        )
        .values(status="FAILED", error_code="INTERRUPTED")
    )


def output(row: ReadingTurn, db: Session | None = None) -> dict[str, Any]:
    # The assembled prompt and credential are never part of a history response.
    context = {k: v for k, v in row.context_info.items() if k != "evidence"}
    answer = row.answer
    if db and not evidence_visible(db, row.context_info.get("evidence", [])):
        context.update(citations=[], pages=[])
        answer = "部分证据已不可见，请重新检索。"
    return {
        "id": str(row.id),
        "source_turn_id": str(row.source_turn_id) if row.source_turn_id else None,
        "status": row.status,
        "question": row.request_data["question"],
        "operation": row.request_data["operation"],
        "scope": row.request_data["scope"],
        "model": row.model,
        "answer": answer,
        "context": context,
        "error_code": row.error_code,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/documents/{doc_id}/ai/conversations")
def conversations(
    doc_id: uuid.UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
) -> dict[str, Any]:
    readable(db, doc_id, auth.user)
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == auth.user.id, Conversation.document_id == doc_id)
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [{"id": str(r.id), "created_at": r.created_at.isoformat()} for r in rows[:limit]],
        "has_more": len(rows) > limit,
    }


@router.post("/documents/{doc_id}/ai/conversations", status_code=201)
def create_conversation(doc_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, str]:
    readable(db, doc_id, auth.user)
    require_permission(db, auth.user.id, "ai.use")
    row = Conversation(user_id=auth.user.id, document_id=doc_id)
    db.add(row)
    db.flush()
    return {"id": str(row.id), "created_at": row.created_at.isoformat()}


@router.get("/ai/conversations/{conversation_id}/turns")
def history(
    conversation_id: uuid.UUID,
    auth: Auth,
    db: DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
) -> dict[str, Any]:
    own_conversation(db, auth, conversation_id)
    expire(db, conversation_id)
    rows = db.scalars(
        select(ReadingTurn)
        .where(ReadingTurn.conversation_id == conversation_id)
        .order_by(ReadingTurn.created_at.desc(), ReadingTurn.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {"items": [output(r, db) for r in reversed(rows[:limit])], "has_more": len(rows) > limit}


@router.post("/ai/conversations/{conversation_id}/turns", status_code=201)
def create_turn(
    conversation_id: uuid.UUID,
    data: ReadingRequest,
    auth: Auth,
    db: DB,
    settings: Config,
    request: Request,
    redis: RedisDep,
) -> dict[str, Any]:
    conversation = own_conversation(db, auth, conversation_id)
    require_permission(db, auth.user.id, "ai.use")
    expire(db, conversation_id)
    if db.scalar(
        select(ReadingTurn.id).where(
            ReadingTurn.conversation_id == conversation_id, ReadingTurn.status.in_(ACTIVE)
        )
    ):
        raise HTTPException(409, "当前对话正在生成，请先停止")
    source = None
    if data.mode != "new":
        source = db.scalar(
            select(ReadingTurn)
            .where(ReadingTurn.conversation_id == conversation_id)
            .order_by(ReadingTurn.created_at.desc(), ReadingTurn.id.desc())
            .limit(1)
        )
        if not source or source.id != data.source_turn_id:
            raise HTTPException(409, "只能重试或重新生成最新一条消息")
        if source.status not in ({"FAILED", "STOPPED"} if data.mode == "retry" else {"COMPLETE"}):
            raise HTTPException(409, "消息状态不支持此操作")
        data = ReadingRequest.model_validate(
            {
                **source.request_data,
                "config_id": str(data.config_id),
                "mode": data.mode,
                "source_turn_id": str(source.id),
            }
        )
    config = own(db, auth, data.config_id)
    allowed(db, config.provider)
    if not config.enabled:
        raise HTTPException(409, "AI 配置已停用")
    secret = decrypt(config, settings).get_secret_value()
    # Exclude replaced answers and failed/partial outputs from subsequent model context.
    replaced = select(ReadingTurn.source_turn_id).where(
        ReadingTurn.conversation_id == conversation_id, ReadingTurn.source_turn_id.is_not(None)
    )
    stmt = select(ReadingTurn).where(
        ReadingTurn.conversation_id == conversation_id,
        ReadingTurn.status == "COMPLETE",
        ReadingTurn.id.not_in(replaced),
    )
    if source:
        stmt = stmt.where(ReadingTurn.id != source.id)
    previous = db.scalars(
        stmt.order_by(ReadingTurn.created_at.desc(), ReadingTurn.id.desc()).limit(4)
    ).all()
    if data.scope == "library":
        limit_retrieval(redis, auth.user.id)
        # Release the global write lock during local CPU embedding and retrieval.
        db.commit()
        try:
            built = build_research(db, data, secret)
        except EmbeddingError:
            raise HTTPException(503, str(EmbeddingError())) from None
        db.expire_all()
        auth = authenticate_session(request, db, settings, lock_writes=True)
        own_conversation(db, auth, conversation_id)
        require_permission(db, auth.user.id, "ai.use")
        config = own(db, auth, data.config_id)
        allowed(db, config.provider)
        if not config.enabled:
            raise HTTPException(409, "AI 配置已停用")
        if db.scalar(
            select(ReadingTurn.id).where(
                ReadingTurn.conversation_id == conversation_id, ReadingTurn.status.in_(ACTIVE)
            )
        ):
            raise HTTPException(409, "当前对话正在生成")
    else:
        if not conversation.document_id:
            raise HTTPException(422, "此对话仅支持整库研究")
        doc = readable(db, conversation.document_id, auth.user)
        # Library responses may depend on evidence that is no longer public.
        previous = [r for r in previous if r.request_data["scope"] != "library"]
        built = build_context(
            db,
            doc,
            data,
            [(r.request_data["question"], r.answer) for r in reversed(previous)],
            secret,
        )
    safe_request = data.model_dump(mode="json")
    # These are private user inputs, but still must not persist a pasted current credential.
    safe_request = json.loads(json.dumps(safe_request).replace(json.dumps(secret)[1:-1], "***"))
    row = ReadingTurn(
        conversation_id=conversation_id,
        source_turn_id=source.id if source else None,
        config_id=config.id,
        model=config.model,
        status="QUEUED",
        request_data=safe_request,
        invocation=built.invocation.model_dump(mode="json"),
        context_info=built.info,
        deadline=datetime.now(UTC) + timedelta(minutes=2),
    )
    db.add(row)
    db.flush()
    record_audit(
        db,
        auth.user.id,
        "ai.reading.create",
        str(row.id),
        request.state.request_id,
        {
            "document_id": str(conversation.document_id) if conversation.document_id else None,
            "operation": data.operation,
            "scope": data.scope,
        },
    )
    return output(row)


def own_turn(db: Session, auth: Auth, turn_id: uuid.UUID) -> ReadingTurn:
    row = db.scalar(
        select(ReadingTurn)
        .join(Conversation)
        .where(ReadingTurn.id == turn_id, Conversation.user_id == auth.user.id)
    )
    if not row:
        raise HTTPException(404, "消息不存在")
    own_conversation(db, auth, row.conversation_id)
    return row


@router.post("/ai/reading/turns/{turn_id}/stop", status_code=204)
def stop(turn_id: uuid.UUID, auth: Auth, db: DB) -> None:
    own_turn(db, auth, turn_id)
    db.execute(
        update(ReadingTurn)
        .where(ReadingTurn.id == turn_id, ReadingTurn.status.in_(ACTIVE))
        .values(status="STOPPED")
    )


def checkpoint(
    factory: Callable[[], Session],
    turn_id: uuid.UUID,
    answer: str,
    terminal: str | None = None,
    code: str | None = None,
) -> str:
    with factory() as db, db.begin():
        row = db.scalar(select(ReadingTurn).where(ReadingTurn.id == turn_id).with_for_update())
        if row is None:
            return "STOPPED"
        if row.status in {"RUNNING", "STOPPED"}:
            row.answer = answer
            if row.status == "RUNNING" and terminal:
                row.status, row.error_code = terminal, code
        return row.status


def event(kind: str, **values: Any) -> str:
    return "data: " + json.dumps({"type": kind, **values}, ensure_ascii=False) + "\n\n"


async def reading_events(
    gateway: AIGateway, data: Invocation, factory: Callable[[], Session], turn_id: uuid.UUID
) -> AsyncIterator[str]:
    answer, terminal, code = "", "STOPPED", None
    pending: asyncio.Task[str] | None = None
    next_checkpoint = 0.0
    try:
        async with aclosing(gateway.stream_chat(data)) as source:
            try:
                while True:
                    pending = asyncio.create_task(anext(source))
                    while True:
                        done, _ = await asyncio.wait({pending}, timeout=1)
                        if monotonic() >= next_checkpoint:
                            state = await run_in_threadpool(checkpoint, factory, turn_id, answer)
                            if state != "RUNNING":
                                # checkpoint already saved the last received partial answer.
                                yield event("done")
                                return
                            next_checkpoint = monotonic() + 1
                        if done:
                            break
                    try:
                        part = pending.result()
                    except StopAsyncIteration:
                        terminal = "COMPLETE"
                        break
                    answer += part
                    yield event("delta", text=part)
            finally:
                # Cancel an in-flight anext BEFORE closing its asynchronous generator.
                with CancelScope(shield=True):
                    if pending:
                        pending.cancel()
                        with suppress(asyncio.CancelledError, StopAsyncIteration, AIError):
                            await pending
        # Save before sending done: a successful stream implies durable history.
        await run_in_threadpool(checkpoint, factory, turn_id, answer, terminal)
        yield event("done")
    except AIError as error:
        terminal, code = "FAILED", error.code
        await run_in_threadpool(checkpoint, factory, turn_id, answer, terminal, code)
        yield event("error", code=code)
    except SQLAlchemyError:
        terminal, code = "FAILED", "HISTORY_UNAVAILABLE"
        yield event("error", code=code)
    finally:
        # Shield only the short persistence operation. Process death uses deadline recovery.
        with CancelScope(shield=True), suppress(SQLAlchemyError):
            await run_in_threadpool(checkpoint, factory, turn_id, answer, terminal, code)


async def research_events(
    gateway: AIGateway,
    data: Invocation,
    factory: Callable[[], Session],
    turn_id: uuid.UUID,
    evidence: list[dict[str, Any]],
) -> AsyncIterator[str]:
    """Buffer model output until sources have been validated; never stream unverified citations."""
    status, answer, code = "STOPPED", "", None
    task = asyncio.create_task(gateway.run(data)) if evidence else None
    try:
        if task:
            while True:
                done, _ = await asyncio.wait({task}, timeout=1)
                if await run_in_threadpool(checkpoint, factory, turn_id, "") != "RUNNING":
                    yield event("done")
                    return
                if done:
                    break
            result = task.result()
            answer, citations = validate_answer(str(result.get("text", "")), evidence)
        else:
            answer, citations = INSUFFICIENT, []

        def save_result() -> bool:
            with factory() as db, db.begin():
                row = db.get(ReadingTurn, turn_id, with_for_update=True)
                if not row or row.status != "RUNNING":
                    return False
                if not evidence_visible(db, evidence):
                    row.answer, row.status = "证据可见性已变化，请重新检索。", "FAILED"
                    row.error_code = "EVIDENCE_CHANGED"
                    return False
                row.answer, row.status = answer, "COMPLETE"
                row.context_info = {**row.context_info, "citations": citations}
                return True

        if await run_in_threadpool(save_result):
            status = "COMPLETE"
            yield event("delta", text=answer)
            yield event("done")
        else:
            answer = ""
            yield event("error", code="EVIDENCE_CHANGED_OR_STOPPED")
    except AIError as error:
        status, code = "FAILED", error.code
        await run_in_threadpool(checkpoint, factory, turn_id, answer, status, code)
        yield event("error", code=code)
    except SQLAlchemyError:
        status, code = "FAILED", "HISTORY_UNAVAILABLE"
        yield event("error", code=code)
    finally:
        with CancelScope(shield=True):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError, AIError):
                    await task
            with suppress(SQLAlchemyError):
                await run_in_threadpool(checkpoint, factory, turn_id, answer, status, code)


@router.post("/ai/reading/turns/{turn_id}/stream")
async def stream_turn(
    turn_id: uuid.UUID,
    auth: Auth,
    db: DB,
    settings: Config,
    redis: RedisDep,
    transport: Transport,
    request: Request,
    factory: Factory,
) -> StreamingResponse:
    row = own_turn(db, auth, turn_id)
    expire(db, row.conversation_id)
    db.refresh(row)
    if row.status != "QUEUED":
        raise HTTPException(409, "此消息已开始或已结束，请刷新历史后重试")
    if not row.config_id:
        raise HTTPException(409, "原 AI 配置已删除，请停止后选择其他配置重试")
    data = Invocation.model_validate({**row.invocation, "config_id": str(row.config_id)})
    config = own(db, auth, row.config_id)
    evidence = row.context_info.get("evidence", [])
    if not evidence_visible(db, evidence):
        raise HTTPException(409, "证据已不可见，请停止此消息并重新检索")
    library = row.request_data["scope"] == "library"
    row.model = config.model
    row.status, row.deadline = (
        "RUNNING",
        datetime.now(UTC) + timedelta(seconds=settings.ai_timeout_seconds + 30),
    )
    # Commits turn state and releases the authorization lock before any provider I/O.
    gateway = prepare(data, auth, db, settings, redis, transport, request)
    return ReadingResponse(
        research_events(gateway, data, factory, turn_id, evidence)
        if library
        else reading_events(gateway, data, factory, turn_id),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )
