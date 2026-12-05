"""Voluntary sandbox tips, configurable branding, and operational indexes."""

import sqlalchemy as sa
from alembic import op

revision = "0009_v1_completion"
down_revision = "0008_research"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tip_preferences",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_table(
        "tip_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("payer_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("resource_id", sa.Uuid(), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_transaction_id", sa.String(128)),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="CREATED"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("payer_id", "idempotency_key", name="uq_tip_request"),
        sa.UniqueConstraint("provider", "provider_transaction_id", name="uq_tip_transaction"),
        sa.CheckConstraint(
            "status IN ('CREATED','PENDING','PAID','FAILED','CANCELLED','REFUNDED')",
            name="tip_status",
        ),
        sa.CheckConstraint("amount_minor BETWEEN 1 AND 100000", name="tip_amount"),
        sa.CheckConstraint("currency IN ('CNY','USD','EUR')", name="tip_currency"),
        sa.CheckConstraint("payer_id <> recipient_id", name="tip_not_self"),
    )
    for name, columns in [
        ("ix_tip_payer_created", ["payer_id", "created_at"]),
        ("ix_tip_recipient_created", ["recipient_id", "created_at"]),
        ("ix_tip_created", ["created_at", "id"]),
        ("ix_tip_orders_resource_id", ["resource_id"]),
    ]:
        op.create_index(name, "tip_orders", columns)
    op.create_table(
        "payment_events",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("event_id", sa.String(128), primary_key=True),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("tip_orders.id"), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_payment_events_order_id", "payment_events", ["order_id"])
    op.create_table(
        "sandbox_payments",
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("tip_orders.id"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint(
            "status IN ('CREATED','PENDING','PAID','FAILED','CANCELLED','REFUNDED')",
            name="sandbox_payment_status",
        ),
    )
    op.create_table(
        "site_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("tagline", sa.String(160), nullable=False),
        sa.Column("primary_color", sa.String(7), nullable=False),
        sa.Column("registration_enabled", sa.Boolean(), nullable=False),
        sa.Column("logo", sa.LargeBinary()),
        sa.CheckConstraint("id=1", name="singleton_site_settings"),
    )
    op.execute(
        "INSERT INTO permissions(code,description) "
        "VALUES ('tip.manage','查看打赏订单与查询支付状态') "
        "ON CONFLICT (code) DO NOTHING"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON tip_preferences, tip_orders, "
        "sandbox_payments, payment_events, site_settings TO campus_app"
    )
    op.create_index("ix_embedding_jobs_status", "embedding_jobs", ["status", "document_id"])


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM tip_orders)
        OR EXISTS (SELECT 1 FROM tip_preferences)
        OR EXISTS (SELECT 1 FROM site_settings) THEN
        RAISE EXCEPTION 'Refusing to discard V1 orders or settings';
        END IF; END $$""")
    op.drop_index("ix_embedding_jobs_status", table_name="embedding_jobs")
    for table in [
        "payment_events",
        "sandbox_payments",
        "tip_orders",
        "tip_preferences",
        "site_settings",
    ]:
        op.drop_table(table)
    # The permission catalog is immutable under identity triggers; retain the dormant code.
