"""Configurable campus taxonomy with same-school many-to-many course relations."""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "0002_taxonomy"
down_revision = "0001_identity"
branch_labels = None
depends_on = None

RESOURCE_TYPES = [
    ("TEXTBOOK", "教材"),
    ("SLIDES", "课件"),
    ("NOTES", "笔记"),
    ("REVIEW", "复习资料"),
    ("PAST_MATERIALS", "往年资料"),
    ("LAB", "实验资料"),
    ("PROJECT", "项目/作业参考"),
    ("PAPER", "论文/文献"),
    ("OTHER", "其他"),
]


def node_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade() -> None:
    op.create_table("schools", *node_columns(), sa.UniqueConstraint("code", name="uq_school_code"))
    op.create_table(
        "colleges",
        *node_columns(),
        sa.Column(
            "school_id", sa.Uuid(), sa.ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_college_school_code"),
        sa.UniqueConstraint("id", "school_id", name="uq_college_id_school"),
    )
    op.create_table(
        "majors",
        *node_columns(),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("college_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["college_id", "school_id"],
            ["colleges.id", "colleges.school_id"],
            ondelete="RESTRICT",
            name="fk_major_college_school",
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_major_school_code"),
        sa.UniqueConstraint("id", "school_id", name="uq_major_id_school"),
    )
    op.create_index("ix_majors_college_id", "majors", ["college_id"])
    op.create_table(
        "courses",
        *node_columns(),
        sa.Column(
            "school_id", sa.Uuid(), sa.ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_course_school_code"),
        sa.UniqueConstraint("id", "school_id", name="uq_course_id_school"),
    )
    op.create_table(
        "course_majors",
        sa.Column("course_id", sa.Uuid(), primary_key=True),
        sa.Column("major_id", sa.Uuid(), primary_key=True),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["course_id", "school_id"],
            ["courses.id", "courses.school_id"],
            ondelete="CASCADE",
            name="fk_link_course_school",
        ),
        sa.ForeignKeyConstraint(
            ["major_id", "school_id"],
            ["majors.id", "majors.school_id"],
            ondelete="RESTRICT",
            name="fk_link_major_school",
        ),
    )
    op.create_index("ix_course_majors_major_id", "course_majors", ["major_id"])
    op.create_table(
        "resource_types", *node_columns(), sa.UniqueConstraint("code", name="uq_resource_type_code")
    )
    op.create_table(
        "catalog_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("single_school", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "default_school_id",
            sa.Uuid(),
            sa.ForeignKey("schools.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.CheckConstraint("id = 1", name="singleton_catalog_settings"),
        sa.CheckConstraint(
            "NOT single_school OR default_school_id IS NOT NULL",
            name="single_school_requires_default",
        ),
    )
    op.execute("INSERT INTO catalog_settings (id, single_school) VALUES (1, false)")
    resource_table = sa.table(
        "resource_types",
        sa.column("id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("name", sa.String()),
        sa.column("sort_order", sa.Integer()),
    )
    op.bulk_insert(
        resource_table,
        [
            {
                "id": uuid.uuid5(uuid.NAMESPACE_URL, f"campus-ai-library/resource-type/{code}"),
                "code": code,
                "name": name,
                "sort_order": i * 10,
            }
            for i, (code, name) in enumerate(RESOURCE_TYPES)
        ],
    )
    op.execute("""INSERT INTO permissions (code, description)
                VALUES ('taxonomy.manage', '管理学校、学院、专业、课程与资料类型')""")
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'campus_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON schools, colleges, majors, courses,
          course_majors, resource_types TO campus_app;
        GRANT SELECT, UPDATE ON catalog_settings TO campus_app;
      END IF;
    END $$;
    """)


def downgrade() -> None:
    # Only disposable empty deployments can drop this stage. Never silently erase campus data.
    op.execute("""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM schools)
         OR EXISTS (SELECT 1 FROM audit_logs)
      THEN RAISE EXCEPTION 'Refusing taxonomy downgrade of initialized installation'; END IF;
    END $$;
    """)
    for table in [
        "catalog_settings",
        "resource_types",
        "course_majors",
        "courses",
        "majors",
        "colleges",
        "schools",
    ]:
        op.drop_table(table)
    # The immutable catalog trigger is disabled only inside this transactional DDL migration.
    op.execute("ALTER TABLE permissions DISABLE TRIGGER permissions_immutable")
    op.execute("DELETE FROM permissions WHERE code='taxonomy.manage'")
    op.execute("ALTER TABLE permissions ENABLE TRIGGER permissions_immutable")
