"""Private reading entries and versioned document locations."""

import sqlalchemy as sa
from alembic import op

revision = "0005_reader"
down_revision = "0004_search_stars"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reading_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("anchor", sa.JSON(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("color", sa.String(16), nullable=False, server_default="yellow"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("kind IN ('HIGHLIGHT','ANNOTATION','NOTE')", name="reading_entry_kind"),
        sa.CheckConstraint("page_number > 0", name="reading_entry_page"),
    )
    op.create_index(
        "ix_reading_owner_document_page",
        "reading_entries",
        ["user_id", "document_id", "page_number"],
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON reading_entries TO campus_app")


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM reading_entries) THEN
            RAISE EXCEPTION 'Refusing to discard private reading entries';
        END IF;
    END $$""")
    op.drop_table("reading_entries")
