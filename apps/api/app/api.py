import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError

from app.audit import record_audit
from app.dependencies import DB, Auth, Config, RedisDep, rate_limit, security_lock
from app.models import (
    AuditLog,
    AuthSession,
    Permission,
    Role,
    RolePermission,
    SystemIdentity,
    User,
    UserPermission,
    UserRole,
)
from app.permissions import (
    OWNER_ONLY,
    PERMISSIONS,
    effective_permissions,
    is_owner,
    require_non_owner_target,
    require_permission,
    user_roles,
)
from app.platform import site_values
from app.schemas import (
    LoginInput,
    PermissionOverrideInput,
    ProfileInput,
    RegisterInput,
    RolePermissionsInput,
    RolesInput,
    StatusInput,
    UploadPermissionInput,
)
from app.security import (
    COOKIE_NAME,
    DUMMY_HASH,
    csrf_token,
    hash_password,
    new_session,
    verify_password,
)

router = APIRouter(prefix="/api/v1")


def profile(db: DB, user: User) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "status": user.status,
        "roles": user_roles(db, user.id),
        "permissions": sorted(effective_permissions(db, user.id)),
        "created_at": user.created_at,
        "permission_overrides": {
            p.permission_code: p.allowed
            for p in db.scalars(select(UserPermission).where(UserPermission.user_id == user.id))
        },
    }


def target_user(db: DB, user_id: uuid.UUID) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "用户不存在")
    return target


@router.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(db: DB, redis: RedisDep) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
        redis.ping()
    except Exception:
        raise HTTPException(503, "依赖服务未就绪") from None
    return {"status": "ok"}


@router.get("/site")
def site(settings: Config, db: DB) -> dict[str, Any]:
    return site_values(db, settings)


@router.post("/auth/register", status_code=201)
def register(
    data: RegisterInput,
    request: Request,
    db: DB,
    settings: Config,
    redis: RedisDep,
) -> dict[str, str]:
    if not site_values(db, settings)["registration_enabled"]:
        raise HTTPException(403, "当前站点暂未开放注册")
    email = str(data.email).lower()
    rate_limit(redis, settings, request, email)
    if db.get(SystemIdentity, 1) is None:
        raise HTTPException(503, "站点尚未完成初始化")
    user = User(
        email=email, password_hash=hash_password(data.password), display_name=data.display_name
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "此邮箱无法注册，请登录或联系管理员") from None
    db.add(UserRole(user_id=user.id, role_code="USER"))
    record_audit(db, user.id, "user.register", str(user.id), request.state.request_id)
    return {"message": "注册成功，请登录"}


@router.post("/auth/login")
def login(
    data: LoginInput,
    request: Request,
    response: Response,
    db: DB,
    settings: Config,
    redis: RedisDep,
) -> dict[str, Any]:
    email = str(data.email).lower()
    rate_limit(redis, settings, request, email)
    security_lock(db)
    user = db.scalar(select(User).where(User.email == email))
    valid = verify_password(user.password_hash if user else DUMMY_HASH, data.password)
    if user is None or not valid or user.status != "active":
        raise HTTPException(401, "邮箱或密码错误，或账号不可用")
    # Rotate any existing browser session on login.
    from app.security import token_digest

    old = request.cookies.get(COOKIE_NAME)
    if old:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_digest(old)))
    token = new_session(db, user, settings)
    record_audit(db, user.id, "auth.login", str(user.id), request.state.request_id)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
        max_age=settings.session_hours * 3600,
    )
    return {"user": profile(db, user), "csrf_token": csrf_token(token, settings)}


@router.get("/auth/me")
def me(auth: Auth, db: DB, settings: Config) -> dict[str, Any]:
    return {"user": profile(db, auth.user), "csrf_token": csrf_token(auth.token, settings)}


@router.post("/auth/logout", status_code=204)
def logout(auth: Auth, db: DB, response: Response, request: Request, settings: Config) -> None:
    db.delete(auth.session)
    record_audit(db, auth.user.id, "auth.logout", str(auth.user.id), request.state.request_id)
    response.delete_cookie(
        COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax"
    )


@router.patch("/users/me")
def update_profile(data: ProfileInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    before = auth.user.display_name
    auth.user.display_name = data.display_name
    record_audit(
        db,
        auth.user.id,
        "user.profile.update",
        str(auth.user.id),
        request.state.request_id,
        {"before": {"display_name": before}, "after": {"display_name": data.display_name}},
    )
    db.flush()
    return profile(db, auth.user)


@router.get("/admin/users")
def list_users(
    auth: Auth,
    db: DB,
    q: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "user.view")
    statement = select(User)
    if q:
        statement = statement.where(
            or_(
                User.email.icontains(q, autoescape=True),
                User.display_name.icontains(q, autoescape=True),
            )
        )
    count = db.scalar(select(func.count()).select_from(statement.subquery()))
    users = db.scalars(
        statement.order_by(User.created_at.desc(), User.id).offset(offset).limit(limit)
    )
    return {"items": [profile(db, user) for user in users], "total": count}


@router.patch("/admin/users/{user_id}/status")
def set_status(
    user_id: uuid.UUID,
    data: StatusInput,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "user.manage")
    target = target_user(db, user_id)
    require_non_owner_target(db, user_id)
    if user_id == auth.user.id:
        raise HTTPException(403, "不能修改自己的账号状态")
    if not is_owner(db, auth.user.id) and (
        "ADMIN" in user_roles(db, user_id)
        or effective_permissions(db, user_id)
        - {"document.upload"}
        - effective_permissions(db, auth.user.id)
    ):
        raise HTTPException(403, "只有 OWNER 可以管理此用户状态")
    before = target.status
    target.status = data.status
    if data.status == "disabled":
        db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
    record_audit(
        db,
        auth.user.id,
        "user.status.update",
        str(user_id),
        request.state.request_id,
        {"before": before, "after": data.status},
    )
    db.flush()
    return profile(db, target)


@router.put("/admin/users/{user_id}/roles")
def set_roles(
    user_id: uuid.UUID,
    data: RolesInput,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "role.manage")
    target = target_user(db, user_id)
    require_non_owner_target(db, user_id)
    before = user_roles(db, user_id)
    db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for code in sorted(set(data.roles)):
        db.add(UserRole(user_id=user_id, role_code=code))
    record_audit(
        db,
        auth.user.id,
        "user.roles.update",
        str(user_id),
        request.state.request_id,
        {"before": before, "after": sorted(set(data.roles))},
    )
    db.flush()
    return profile(db, target)


def apply_override(
    user_id: uuid.UUID,
    permission: str,
    allowed: bool | None,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    target = target_user(db, user_id)
    require_non_owner_target(db, user_id)
    if permission not in PERMISSIONS or permission in OWNER_ONLY:
        raise HTTPException(422, "权限不存在或属于 OWNER 保留权限")
    current = db.get(UserPermission, (user_id, permission))
    before = current.allowed if current else None
    if allowed is None:
        if current:
            db.delete(current)
    elif current:
        current.allowed = allowed
    else:
        db.add(UserPermission(user_id=user_id, permission_code=permission, allowed=allowed))
    record_audit(
        db,
        auth.user.id,
        "user.permission.update",
        str(user_id),
        request.state.request_id,
        {"permission": permission, "before": before, "after": allowed},
    )
    db.flush()
    return profile(db, target)


@router.put("/admin/users/{user_id}/upload-permission")
def set_upload(
    user_id: uuid.UUID,
    data: UploadPermissionInput,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "user.grant_upload")
    return apply_override(user_id, "document.upload", data.allowed, auth, db, request)


@router.put("/admin/users/{user_id}/permissions/{permission}")
def set_permission(
    user_id: uuid.UUID,
    permission: str,
    data: PermissionOverrideInput,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "permission.manage")
    return apply_override(user_id, permission, data.allowed, auth, db, request)


@router.get("/admin/permissions")
def list_permissions(auth: Auth, db: DB) -> list[dict[str, Any]]:
    require_permission(db, auth.user.id, "user.view")
    return [
        {"code": p.code, "description": p.description, "owner_only": p.code in OWNER_ONLY}
        for p in db.scalars(select(Permission).order_by(Permission.code))
    ]


@router.get("/admin/roles")
def list_roles(auth: Auth, db: DB) -> list[dict[str, Any]]:
    require_permission(db, auth.user.id, "user.view")
    return [
        {
            "code": r.code,
            "description": r.description,
            "permissions": sorted(PERMISSIONS)
            if r.code == "OWNER"
            else sorted(
                db.scalars(
                    select(RolePermission.permission_code).where(RolePermission.role_code == r.code)
                )
            ),
        }
        for r in db.scalars(select(Role).order_by(Role.code))
    ]


@router.put("/admin/roles/{role_code}/permissions")
def set_role_permissions(
    role_code: str,
    data: RolePermissionsInput,
    auth: Auth,
    db: DB,
    request: Request,
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "permission.manage")
    if role_code not in {"USER", "ADMIN"}:
        raise HTTPException(403, "不可修改此角色")
    requested = set(data.permissions)
    if not requested <= set(PERMISSIONS) - OWNER_ONLY:
        raise HTTPException(422, "包含未知权限或 OWNER 保留权限")
    before = sorted(
        db.scalars(
            select(RolePermission.permission_code).where(RolePermission.role_code == role_code)
        )
    )
    db.execute(delete(RolePermission).where(RolePermission.role_code == role_code))
    for code in sorted(requested):
        db.add(RolePermission(role_code=role_code, permission_code=code))
    record_audit(
        db,
        auth.user.id,
        "role.permissions.update",
        role_code,
        request.state.request_id,
        {"before": before, "after": sorted(requested)},
    )
    return {"code": role_code, "permissions": sorted(requested)}


@router.get("/admin/audit")
def list_audit(
    auth: Auth,
    db: DB,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "audit.view")
    logs = db.scalars(
        select(AuditLog)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .offset(offset)
        .limit(limit)
    )
    return {
        "total": db.scalar(select(func.count()).select_from(AuditLog)),
        "items": [
            {
                "id": str(row.id),
                "actor_id": str(row.actor_id) if row.actor_id else None,
                "action": row.action,
                "target_id": row.target_id,
                "details": row.details,
                "request_id": row.request_id,
                "created_at": row.created_at,
            }
            for row in logs
        ],
    }
