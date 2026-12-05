"""Private, document-scoped AI reading conversations."""

import sqlalchemy as sa
from alembic import op

revision = "0007_ai_reading"
down_revision = "0006_byok"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_ai_conversation_owner_document",
        "ai_conversations",
        ["user_id", "document_id", "created_at"],
    )
    op.create_table(
        "ai_reading_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("ai_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_turn_id", sa.Uuid(), sa.ForeignKey("ai_reading_turns.id")),
        sa.Column(
            "config_id", sa.Uuid(), sa.ForeignKey("ai_configurations.id", ondelete="SET NULL")
        ),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("request_data", sa.JSON(), nullable=False),
        sa.Column("invocation", sa.JSON(), nullable=False),
        sa.Column("context_info", sa.JSON(), nullable=False),
        sa.Column("answer", sa.Text(), server_default="", nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED','RUNNING','COMPLETE','STOPPED','FAILED')", name="ai_reading_status"
        ),
    )
    op.create_index(
        "ix_ai_turn_conversation_created",
        "ai_reading_turns",
        ["conversation_id", "created_at", "id"],
    )
    op.create_index(
        "uq_ai_active_turn",
        "ai_reading_turns",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('QUEUED','RUNNING')"),
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ai_conversations, ai_reading_turns TO campus_app"
    )


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM ai_conversations) THEN
        RAISE EXCEPTION 'Refusing to discard private AI conversations'; END IF; END $$""")
    op.drop_table("ai_reading_turns")
    op.drop_table("ai_conversations")
