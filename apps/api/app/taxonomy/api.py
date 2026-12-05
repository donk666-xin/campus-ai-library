import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from app.audit import record_audit
from app.dependencies import DB, Auth
from app.permissions import require_permission
from app.taxonomy import service as svc
from app.taxonomy.models import College, Course, CourseMajor, Major, ResourceType, School
from app.taxonomy.schemas import (
    CollegeInput,
    CourseInput,
    Kind,
    MajorInput,
    NodeInput,
    NodeUpdate,
    SettingsInput,
)

router = APIRouter(prefix="/api/v1", tags=["campus taxonomy"])


@router.get("/catalog/settings")
def catalog_settings(db: DB) -> dict[str, Any]:
    config = svc.settings(db)
    return {
        "single_school": config.single_school,
        "default_school_id": str(config.default_school_id) if config.default_school_id else None,
    }


@router.get("/schools")
def schools(
    db: DB, offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=100)
) -> dict[str, Any]:
    return svc.page(db, svc.public_schools(db), School, offset, limit)


@router.get("/colleges")
def colleges(
    db: DB,
    school_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    stmt = svc.public_colleges(db)
    if school_id:
        stmt = stmt.where(College.school_id == school_id)
    return svc.page(db, stmt, College, offset, limit)


@router.get("/colleges/{college_id}")
def college_detail(college_id: uuid.UUID, db: DB) -> dict[str, Any]:
    college = db.scalar(svc.public_colleges(db).where(College.id == college_id))
    if college is None:
        raise HTTPException(404, "学院不存在或当前不可见")
    school = db.get(School, college.school_id)
    return {**svc.describe(db, college), "school_name": school.name if school else ""}


@router.get("/majors")
def majors(
    db: DB,
    school_id: uuid.UUID | None = None,
    college_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    stmt = svc.public_majors(db)
    if school_id:
        stmt = stmt.where(Major.school_id == school_id)
    if college_id:
        stmt = stmt.where(Major.college_id == college_id)
    return svc.page(db, stmt, Major, offset, limit)


@router.get("/courses")
def courses(
    db: DB,
    school_id: uuid.UUID | None = None,
    college_id: uuid.UUID | None = None,
    major_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    stmt = svc.public_courses(db)
    if school_id:
        stmt = stmt.where(Course.school_id == school_id)
    if college_id or major_id:
        eligible = svc.public_majors(db).with_only_columns(Major.id)
        if college_id:
            eligible = eligible.where(Major.college_id == college_id)
        if major_id:
            eligible = eligible.where(Major.id == major_id)
        # Subquery keeps multi-major courses distinct and pagination/counts consistent.
        stmt = stmt.where(
            Course.id.in_(select(CourseMajor.course_id).where(CourseMajor.major_id.in_(eligible)))
        )
    return svc.page(db, stmt, Course, offset, limit)


@router.get("/courses/{course_id}")
def course_detail(course_id: uuid.UUID, db: DB) -> dict[str, Any]:
    course = db.scalar(svc.public_courses(db).where(Course.id == course_id))
    if course is None:
        raise HTTPException(404, "课程不存在或当前不可见")
    rows = db.execute(
        svc.public_majors(db)
        .add_columns(College.name.label("college_name"))
        .join(College, Major.college_id == College.id)
        .join(CourseMajor, Major.id == CourseMajor.major_id)
        .where(CourseMajor.course_id == course_id)
        .order_by(Major.sort_order, Major.name, Major.id)
    )
    school = db.get(School, course.school_id)
    return {
        **svc.describe(db, course),
        "school_name": school.name if school else "",
        "majors": [
            {**svc.describe(db, major), "college_name": college_name}
            for major, college_name in rows
        ],
    }


@router.get("/resource-types")
def resource_types(
    db: DB, offset: int = Query(0, ge=0), limit: int = Query(24, ge=1, le=100)
) -> dict[str, Any]:
    return svc.page(
        db,
        select(ResourceType).where(ResourceType.is_active.is_(True)),
        ResourceType,
        offset,
        limit,
    )


@router.put("/admin/taxonomy/settings")
def update_settings(data: SettingsInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    if data.default_school_id:
        svc.active_school(db, data.default_school_id)
    before = catalog_settings(db)
    config = svc.settings(db)
    config.single_school = data.single_school
    config.default_school_id = data.default_school_id
    svc.flush(db)
    after = catalog_settings(db)
    record_audit(
        db,
        auth.user.id,
        "taxonomy.settings.update",
        "catalog",
        request.state.request_id,
        {"before": before, "after": after},
    )
    return after


@router.get("/admin/taxonomy/{kind}")
def admin_list(
    kind: Kind,
    auth: Auth,
    db: DB,
    school_id: uuid.UUID | None = None,
    college_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    model = svc.MODELS[kind]
    stmt = select(model)
    if school_id:
        if kind == "colleges":
            stmt = stmt.where(College.school_id == school_id)
        elif kind == "majors":
            stmt = stmt.where(Major.school_id == school_id)
        elif kind == "courses":
            stmt = stmt.where(Course.school_id == school_id)
    if college_id and kind == "majors":
        stmt = stmt.where(Major.college_id == college_id)
    return svc.page(db, stmt, model, offset, limit, admin=True)


def finish_create(
    row: svc.Node, kind: Kind, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    svc.flush(db)
    result = svc.admin_describe(db, row)
    record_audit(
        db,
        auth.user.id,
        f"taxonomy.{kind}.create",
        str(row.id),
        request.state.request_id,
        {"after": result},
    )
    return result


@router.post("/admin/taxonomy/schools", status_code=201)
def create_school(data: NodeInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    row = School(**data.model_dump())
    db.add(row)
    return finish_create(row, "schools", auth, db, request)


@router.post("/admin/taxonomy/colleges", status_code=201)
def create_college(data: CollegeInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    svc.active_school(db, data.school_id)
    row = College(**data.model_dump())
    db.add(row)
    return finish_create(row, "colleges", auth, db, request)


@router.post("/admin/taxonomy/majors", status_code=201)
def create_major(data: MajorInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    college = svc.active_college(db, data.college_id)
    row = Major(**data.model_dump(), school_id=college.school_id)
    db.add(row)
    return finish_create(row, "majors", auth, db, request)


@router.post("/admin/taxonomy/courses", status_code=201)
def create_course(data: CourseInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    svc.active_school(db, data.school_id)
    row = Course(**data.model_dump(exclude={"major_ids"}))
    db.add(row)
    svc.flush(db)
    svc.replace_course_majors(db, row, data.major_ids)
    return finish_create(row, "courses", auth, db, request)


@router.post("/admin/taxonomy/resource-types", status_code=201)
def create_resource_type(data: NodeInput, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    row = ResourceType(**data.model_dump())
    db.add(row)
    return finish_create(row, "resource-types", auth, db, request)


@router.patch("/admin/taxonomy/{kind}/{item_id}")
def update_node(
    kind: Kind, item_id: uuid.UUID, data: NodeUpdate, auth: Auth, db: DB, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "taxonomy.manage")
    row = svc.node(db, kind, item_id)
    before = svc.admin_describe(db, row)
    if isinstance(row, School) and data.is_active is False:
        config = svc.settings(db)
        if config.single_school and config.default_school_id == item_id:
            raise HTTPException(409, "请先更改单校模式设置，再停用当前学校")
    if data.is_active is True:
        if isinstance(row, College | Course):
            svc.active_school(db, row.school_id)
        elif isinstance(row, Major):
            svc.active_college(db, row.college_id)
    if data.major_ids is not None:
        if not isinstance(row, Course):
            raise HTTPException(422, "只有课程可以关联专业")
        svc.replace_course_majors(db, row, data.major_ids)
    for field, value in data.model_dump(exclude_unset=True, exclude={"major_ids"}).items():
        setattr(row, field, value)
    svc.flush(db)
    result = svc.admin_describe(db, row)
    record_audit(
        db,
        auth.user.id,
        f"taxonomy.{kind}.update",
        str(row.id),
        request.state.request_id,
        {"before": before, "after": result},
    )
    return result


@router.delete("/admin/taxonomy/{kind}/{item_id}", status_code=204)
def delete_node(kind: Kind, item_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> None:
    require_permission(db, auth.user.id, "taxonomy.manage")
    row = svc.node(db, kind, item_id)
    before = svc.admin_describe(db, row)
    db.delete(row)
    svc.flush(db)
    record_audit(
        db,
        auth.user.id,
        f"taxonomy.{kind}.delete",
        str(item_id),
        request.state.request_id,
        {"before": before},
    )
