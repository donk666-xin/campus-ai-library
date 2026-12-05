import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from app.dependencies import DB, Auth
from app.documents.models import Document
from app.documents.service import get_document, is_public, public_documents
from app.documents.stars import set_star, star_state
from app.models import User
from app.permissions import require_permission
from app.search.service import SearchQuery, SearchService, get_search_service, terms

router = APIRouter(prefix="/api/v1", tags=["search-stars"])
Search = Annotated[SearchService, Depends(get_search_service)]


@router.get("/search")
def search(
    db: DB,
    service: Search,
    q: str = Query("", max_length=200),
    course_id: uuid.UUID | None = None,
    resource_type_id: uuid.UUID | None = None,
    year: int | None = Query(None, ge=1900, le=2200),
    file_type: str | None = Query(None, max_length=16),
    uploader_id: uuid.UUID | None = None,
    sort: Literal["relevance", "stars", "newest"] = "relevance",
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    if len(terms(q)) > 8:
        raise HTTPException(422, "请使用不超过 8 个检索词")
    return service.search(
        db,
        SearchQuery(
            q, course_id, resource_type_id, year, file_type, uploader_id, sort, offset, limit
        ),
    )


@router.get("/search/uploaders")
def uploaders(
    db: DB, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100)
) -> dict[str, Any]:
    rows = db.execute(
        select(User.id, User.display_name)
        .where(User.id.in_(public_documents(db).with_only_columns(Document.uploader_id)))
        .order_by(User.display_name, User.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [{"id": str(row.id), "name": row.display_name} for row in rows[:limit]],
        "has_more": len(rows) > limit,
    }


@router.get("/documents/popular")
def popular(
    db: DB,
    service: Search,
    mode: Literal["stars", "recent"] = "recent",
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    return service.search(db, SearchQuery(sort=mode, offset=offset, limit=limit))


@router.get("/users/me/starred")
def starred(
    auth: Auth,
    db: DB,
    service: Search,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    return service.search(
        db, SearchQuery(starred_by=auth.user.id, sort="newest", offset=offset, limit=limit)
    )


@router.get("/documents/{doc_id}/star")
def state(doc_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.view")
    doc = get_document(db, doc_id)
    if not is_public(db, doc):
        raise HTTPException(404, "资料不存在或不可见")
    return star_state(db, doc_id, auth.user.id)


@router.put("/documents/{doc_id}/star")
def star(doc_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    return set_star(db, doc_id, auth.user.id, True, request.state.request_id)


@router.delete("/documents/{doc_id}/star")
def unstar(doc_id: uuid.UUID, auth: Auth, db: DB, request: Request) -> dict[str, Any]:
    return set_star(db, doc_id, auth.user.id, False, request.state.request_id)


@router.get("/documents/{doc_id}/location/{chunk_id}")
def location(doc_id: uuid.UUID, chunk_id: uuid.UUID, auth: Auth, db: DB) -> dict[str, Any]:
    from app.reader.service import chunk_location, readable

    return chunk_location(db, readable(db, doc_id, auth.user), chunk_id)
