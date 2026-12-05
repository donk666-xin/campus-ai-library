import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class CatalogFields:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class School(CatalogFields, Base):
    __tablename__ = "schools"
    __table_args__ = (UniqueConstraint("code", name="uq_school_code"),)


class College(CatalogFields, Base):
    __tablename__ = "colleges"
    __table_args__ = (
        UniqueConstraint("school_id", "code", name="uq_college_school_code"),
        UniqueConstraint("id", "school_id", name="uq_college_id_school"),
    )
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="RESTRICT"))


class Major(CatalogFields, Base):
    __tablename__ = "majors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["college_id", "school_id"],
            ["colleges.id", "colleges.school_id"],
            ondelete="RESTRICT",
            name="fk_major_college_school",
        ),
        UniqueConstraint("school_id", "code", name="uq_major_school_code"),
        UniqueConstraint("id", "school_id", name="uq_major_id_school"),
    )
    school_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    college_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)


class Course(CatalogFields, Base):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("school_id", "code", name="uq_course_school_code"),
        UniqueConstraint("id", "school_id", name="uq_course_id_school"),
    )
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="RESTRICT"))


class CourseMajor(Base):
    __tablename__ = "course_majors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["course_id", "school_id"],
            ["courses.id", "courses.school_id"],
            ondelete="CASCADE",
            name="fk_link_course_school",
        ),
        ForeignKeyConstraint(
            ["major_id", "school_id"],
            ["majors.id", "majors.school_id"],
            ondelete="RESTRICT",
            name="fk_link_major_school",
        ),
    )
    course_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    major_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, index=True)
    school_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class ResourceType(CatalogFields, Base):
    __tablename__ = "resource_types"
    __table_args__ = (UniqueConstraint("code", name="uq_resource_type_code"),)


class CatalogSettings(Base):
    __tablename__ = "catalog_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton_catalog_settings"),
        CheckConstraint(
            "NOT single_school OR default_school_id IS NOT NULL",
            name="single_school_requires_default",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    single_school: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    default_school_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schools.id", ondelete="RESTRICT"), nullable=True
    )
