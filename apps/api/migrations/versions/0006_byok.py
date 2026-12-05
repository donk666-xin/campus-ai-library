"""Private encrypted BYOK credentials and OWNER provider policy."""

import sqlalchemy as sa
from alembic import op

revision = "0006_byok"
down_revision = "0005_reader"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_provider_policies",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("allowed", sa.Boolean(), nullable=False),
    )
    for provider in ["openai", "anthropic", "gemini", "deepseek", "openai_compatible"]:
        op.execute(
            sa.text("INSERT INTO ai_provider_policies VALUES (:provider,true)").bindparams(
                provider=provider
            )
        )
    op.create_table(
        "ai_configurations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "provider",
            sa.String(32),
            sa.ForeignKey("ai_provider_policies.provider"),
            nullable=False,
        ),
        sa.Column("endpoint", sa.String(300), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("credential", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("NOT is_default OR enabled", name="ai_default_enabled"),
    )
    op.create_index("ix_ai_configurations_user_id", "ai_configurations", ["user_id"])
    op.create_index(
        "uq_ai_user_default",
        "ai_configurations",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ai_configurations TO campus_app")
    op.execute("GRANT SELECT, UPDATE ON ai_provider_policies TO campus_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM ai_configurations) THEN
        RAISE EXCEPTION 'Refusing to discard BYOK credentials'; END IF; END $$""")
    op.drop_table("ai_configurations")
    op.drop_table("ai_provider_policies")
