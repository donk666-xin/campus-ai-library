import uuid
from typing import Any, cast

from fastapi import HTTPException
from sqlalchemy import Select, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.taxonomy.models import (
    CatalogSettings,
    College,
    Course,
    CourseMajor,
    Major,
    ResourceType,
    School,
)
from app.taxonomy.schemas import Kind

Node = School | College | Major | Course | ResourceType
MODELS: dict[str, type[Node]] = {
    "schools": School,
    "colleges": College,
    "majors": Major,
    "courses": Course,
    "resource-types": ResourceType,
}


def settings(db: Session) -> CatalogSettings:
    row = db.get(CatalogSettings, 1)
    if row is None:
        raise HTTPException(503, "分类配置尚未初始化，请完成数据库迁移")
    return row


def node(db: Session, kind: Kind, item_id: uuid.UUID) -> Node:
    row = db.get(MODELS[kind], item_id)
    if row is None:
        raise HTTPException(404, "分类记录不存在")
    return cast(Node, row)


def active_school(db: Session, school_id: uuid.UUID) -> School:
    school = db.get(School, school_id)
    if school is None or not school.is_active:
        raise HTTPException(422, "请选择存在且已启用的学校")
    return school


def active_college(db: Session, college_id: uuid.UUID) -> College:
    college = db.get(College, college_id)
    if college is None or not college.is_active:
        raise HTTPException(422, "请选择存在且已启用的学院")
    active_school(db, college.school_id)
    return college


def describe(db: Session, row: Node) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": str(row.id),
        "code": row.code,
        "name": row.name,
        "description": row.description,
        "is_active": row.is_active,
        "sort_order": row.sort_order,
    }
    if isinstance(row, College | Major | Course):
        result["school_id"] = str(row.school_id)
    if isinstance(row, Major):
        result["college_id"] = str(row.college_id)
    return result


def admin_describe(db: Session, row: Node) -> dict[str, Any]:
    result = describe(db, row)
    if isinstance(row, Course):
        result["major_ids"] = [
            str(value)
            for value in db.scalars(
                select(CourseMajor.major_id)
                .where(CourseMajor.course_id == row.id)
                .order_by(CourseMajor.major_id)
            )
        ]
    return result


def flush(db: Session) -> None:
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "代码已存在，或该记录仍被下级分类、课程或配置引用") from None


def replace_course_majors(db: Session, course: Course, ids: list[uuid.UUID]) -> None:
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "同一课程不能重复关联相同专业")
    existing = set(
        db.scalars(select(CourseMajor.major_id).where(CourseMajor.course_id == course.id))
    )
    # Retain historical links to inactive majors when editing unrelated course metadata.
    # Newly added links must target active taxonomy. Validate all before changing any link.
    for major_id in ids:
        major = db.get(Major, major_id)
        if major is None or major.school_id != course.school_id:
            raise HTTPException(422, "课程只能关联本校存在的专业")
        if major_id not in existing:
            if not major.is_active:
                raise HTTPException(422, "课程只能新增关联已启用的专业")
            active_college(db, major.college_id)
    db.execute(delete(CourseMajor).where(CourseMajor.course_id == course.id))
    for major_id in ids:
        db.add(CourseMajor(course_id=course.id, major_id=major_id, school_id=course.school_id))


def public_schools(db: Session) -> Select[tuple[School]]:
    stmt = select(School).where(School.is_active.is_(True))
    config = settings(db)
    if config.single_school:
        stmt = stmt.where(School.id == config.default_school_id)
    return stmt


def school_ids(db: Session) -> Select[tuple[uuid.UUID]]:
    return public_schools(db).with_only_columns(School.id)


def public_colleges(db: Session) -> Select[tuple[College]]:
    return select(College).where(College.is_active.is_(True), College.school_id.in_(school_ids(db)))


def public_majors(db: Session) -> Select[tuple[Major]]:
    return select(Major).where(
        Major.is_active.is_(True),
        Major.college_id.in_(public_colleges(db).with_only_columns(College.id)),
    )


def public_courses(db: Session) -> Select[tuple[Course]]:
    return select(Course).where(Course.is_active.is_(True), Course.school_id.in_(school_ids(db)))


def page(
    db: Session,
    stmt: Select[Any],
    model: type[Node],
    offset: int,
    limit: int,
    *,
    admin: bool = False,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(model.sort_order, model.name, model.id).offset(offset).limit(limit)
    )
    serialize = admin_describe if admin else describe
    return {"items": [serialize(db, row) for row in rows], "total": total}
