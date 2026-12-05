import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RolePermission, SystemIdentity, UserPermission, UserRole

PERMISSIONS = {
    "document.view": "查看资料",
    "document.download": "下载资料",
    "document.upload": "上传资料",
    "document.edit_own": "编辑自己的资料",
    "document.delete_own": "删除自己的资料",
    "document.edit_all": "编辑全部资料",
    "document.delete_all": "删除全部资料",
    "document.approve": "审核资料",
    "user.view": "查看用户",
    "user.manage": "管理普通用户状态",
    "user.grant_upload": "管理用户上传授权",
    "role.manage": "管理用户角色",
    "permission.manage": "管理角色及用户权限",
    "ai.use": "使用个人 AI 配置",
    "system.manage": "管理系统",
    "audit.view": "查看审计日志",
    "taxonomy.manage": "管理学校、学院、专业、课程与资料类型",
    "tip.manage": "查看打赏订单与查询支付状态",
}
# Control-plane powers remain OWNER-only even if malformed assignments exist.
OWNER_ONLY = {"role.manage", "permission.manage", "user.grant_upload", "system.manage"}
USER_DEFAULTS = {
    "document.view",
    "document.download",
    "document.edit_own",
    "document.delete_own",
    "ai.use",
}
ADMIN_DEFAULTS = USER_DEFAULTS | {"user.view", "user.manage", "audit.view"}


def is_owner(db: Session, user_id: uuid.UUID) -> bool:
    return db.scalar(select(SystemIdentity.owner_user_id).where(SystemIdentity.id == 1)) == user_id


def user_roles(db: Session, user_id: uuid.UUID) -> list[str]:
    if is_owner(db, user_id):
        return ["OWNER"]
    return sorted(db.scalars(select(UserRole.role_code).where(UserRole.user_id == user_id)))


def effective_permissions(db: Session, user_id: uuid.UUID) -> set[str]:
    if is_owner(db, user_id):
        return set(PERMISSIONS)
    granted = set(
        db.scalars(
            select(RolePermission.permission_code)
            .join(UserRole, RolePermission.role_code == UserRole.role_code)
            .where(UserRole.user_id == user_id)
        )
    )
    for override in db.scalars(select(UserPermission).where(UserPermission.user_id == user_id)):
        if override.allowed:
            granted.add(override.permission_code)
        else:
            granted.discard(override.permission_code)
    return granted - OWNER_ONLY


def require_permission(db: Session, user_id: uuid.UUID, permission: str) -> None:
    if permission not in effective_permissions(db, user_id):
        raise HTTPException(403, "没有执行此操作的权限")


def require_non_owner_target(db: Session, target_id: uuid.UUID) -> None:
    if is_owner(db, target_id):
        raise HTTPException(403, "OWNER 身份、状态和核心权限不可修改")
