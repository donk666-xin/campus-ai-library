"""Identity, RBAC, sessions and append-only audit foundation."""

import sqlalchemy as sa
from alembic import op

revision = "0001_identity"
down_revision = None
branch_labels = None
depends_on = None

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
}


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="user_status"),
    )
    op.create_table(
        "roles",
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False),
    )
    op.create_table(
        "permissions",
        sa.Column("code", sa.String(64), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False),
    )
    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role_code", sa.String(32), sa.ForeignKey("roles.code"), primary_key=True),
        sa.CheckConstraint("role_code <> 'OWNER'", name="no_assignable_owner"),
    )
    op.create_table(
        "role_permissions",
        sa.Column("role_code", sa.String(32), sa.ForeignKey("roles.code"), primary_key=True),
        sa.Column(
            "permission_code", sa.String(64), sa.ForeignKey("permissions.code"), primary_key=True
        ),
    )
    op.create_table(
        "user_permissions",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column(
            "permission_code", sa.String(64), sa.ForeignKey("permissions.code"), primary_key=True
        ),
        sa.Column("allowed", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "system_identity",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False, unique=True
        ),
        sa.CheckConstraint("id = 1", name="singleton_identity"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_id", sa.String(80), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("request_id", "id", name="audit_request_entry"),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    roles = sa.table("roles", sa.column("code", sa.String), sa.column("description", sa.String))
    perms = sa.table(
        "permissions", sa.column("code", sa.String), sa.column("description", sa.String)
    )
    grants = sa.table(
        "role_permissions",
        sa.column("role_code", sa.String),
        sa.column("permission_code", sa.String),
    )
    op.bulk_insert(
        roles,
        [
            {"code": "OWNER", "description": "唯一系统所有者（不可分配）"},
            {"code": "ADMIN", "description": "受委派管理员"},
            {"code": "USER", "description": "普通用户"},
        ],
    )
    op.bulk_insert(perms, [{"code": k, "description": v} for k, v in PERMISSIONS.items()])
    baseline = {
        "document.view",
        "document.download",
        "document.edit_own",
        "document.delete_own",
        "ai.use",
    }
    op.bulk_insert(
        grants,
        [
            {"role_code": role, "permission_code": code}
            for role, codes in {
                "USER": baseline,
                "ADMIN": baseline | {"user.view", "user.manage", "audit.view"},
            }.items()
            for code in sorted(codes)
        ],
    )
    op.execute("""
    CREATE FUNCTION protect_identity() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      RAISE EXCEPTION 'System identity is immutable';
    END $$;
    CREATE TRIGGER identity_immutable BEFORE UPDATE OR DELETE ON system_identity
      FOR EACH ROW EXECUTE FUNCTION protect_identity();
    CREATE TRIGGER identity_no_truncate BEFORE TRUNCATE ON system_identity
      FOR EACH STATEMENT EXECUTE FUNCTION protect_identity();
    CREATE FUNCTION protect_owner_user() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF EXISTS (SELECT 1 FROM system_identity WHERE owner_user_id = OLD.id) THEN
        IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Cannot delete OWNER'; END IF;
        IF NEW.status <> 'active' OR NEW.id <> OLD.id OR NEW.email <> OLD.email THEN
          RAISE EXCEPTION 'Cannot alter OWNER identity or status';
        END IF;
      END IF;
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER owner_user_protected BEFORE UPDATE OR DELETE ON users
      FOR EACH ROW EXECUTE FUNCTION protect_owner_user();
    CREATE TRIGGER users_no_truncate BEFORE TRUNCATE ON users
      FOR EACH STATEMENT EXECUTE FUNCTION protect_identity();
    CREATE FUNCTION validate_owner_identity() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM users WHERE id = NEW.owner_user_id AND status = 'active') THEN
        RAISE EXCEPTION 'OWNER must be active';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER owner_identity_valid BEFORE INSERT ON system_identity
      FOR EACH ROW EXECUTE FUNCTION validate_owner_identity();
    CREATE FUNCTION protect_permission_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.permission_code IN
        ('role.manage','permission.manage','user.grant_upload','system.manage')
      THEN RAISE EXCEPTION 'OWNER control permissions are not assignable'; END IF;
      IF TG_TABLE_NAME = 'user_permissions' THEN
        IF EXISTS (SELECT 1 FROM system_identity WHERE owner_user_id = NEW.user_id)
        THEN RAISE EXCEPTION 'Cannot override OWNER permissions'; END IF;
      ELSE
        IF NEW.role_code = 'OWNER' THEN RAISE EXCEPTION 'OWNER permissions are immutable'; END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER user_permission_guard BEFORE INSERT OR UPDATE ON user_permissions
      FOR EACH ROW EXECUTE FUNCTION protect_permission_assignment();
    CREATE TRIGGER role_permission_guard BEFORE INSERT OR UPDATE ON role_permissions
      FOR EACH ROW EXECUTE FUNCTION protect_permission_assignment();
    CREATE TRIGGER roles_immutable BEFORE UPDATE OR DELETE ON roles
      FOR EACH ROW EXECUTE FUNCTION protect_identity();
    CREATE TRIGGER permissions_immutable BEFORE UPDATE OR DELETE ON permissions
      FOR EACH ROW EXECUTE FUNCTION protect_identity();
    CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON audit_logs
      FOR EACH ROW EXECUTE FUNCTION protect_identity();
    CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_logs
      FOR EACH STATEMENT EXECUTE FUNCTION protect_identity();
    """)
    # Optional restricted runtime role provisioned by the Compose init script.
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'campus_app') THEN
        GRANT USAGE ON SCHEMA public TO campus_app;
        GRANT SELECT ON ALL TABLES IN SCHEMA public TO campus_app;
        GRANT INSERT, UPDATE ON users TO campus_app;
        GRANT INSERT, UPDATE, DELETE ON sessions, user_roles, user_permissions, role_permissions
          TO campus_app;
        GRANT INSERT ON audit_logs TO campus_app;
      END IF;
    END $$;
    """)


def downgrade() -> None:
    # Never silently destroy initialized identities or audit history.
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM audit_logs) THEN
        RAISE EXCEPTION 'Refusing destructive downgrade of initialized installation';
      END IF;
    END $$;
    """)
    for table in [
        "audit_logs",
        "sessions",
        "system_identity",
        "user_permissions",
        "role_permissions",
        "user_roles",
        "permissions",
        "roles",
        "users",
    ]:
        op.drop_table(table)
    for function in [
        "protect_permission_assignment",
        "validate_owner_identity",
        "protect_owner_user",
        "protect_identity",
    ]:
        op.execute(f"DROP FUNCTION {function}()")
