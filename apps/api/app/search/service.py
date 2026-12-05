import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from app.research.embedding import Embedder

from sqlalchemy import case, func, literal, or_, select, text
from sqlalchemy.orm import Session

from app.documents.models import Document, DocumentChunk, DocumentStar
from app.documents.service import describe, now, public_documents
from app.taxonomy.models import Course

Sort = Literal["relevance", "stars", "newest", "recent"]


@dataclass(frozen=True)
class SearchQuery:
    q: str = ""
    course_id: uuid.UUID | None = None
    resource_type_id: uuid.UUID | None = None
    year: int | None = None
    file_type: str | None = None
    uploader_id: uuid.UUID | None = None
    sort: Sort = "relevance"
    offset: int = 0
    limit: int = 24
    starred_by: uuid.UUID | None = None


class SearchService(Protocol):
    def search(self, db: Session, query: SearchQuery) -> dict[str, Any]: ...
    def retrieve(
        self,
        db: Session,
        query: SearchQuery,
        *,
        encoder: "Embedder",
        mode: Literal["semantic", "hybrid"] = "hybrid",
    ) -> dict[str, Any]: ...


class RankingService(Protocol):
    def order(self, sort: Sort, relevance: Any, stars: Any, recent: Any) -> list[Any]: ...


class BasicRankingService:
    def order(self, sort: Sort, relevance: Any, stars: Any, recent: Any) -> list[Any]:
        stable = [Document.created_at.desc(), Document.id]
        if sort == "newest":
            return stable
        if sort == "stars":
            return [stars.desc(), *stable]
        if sort == "recent":
            return [recent.desc(), stars.desc(), *stable]
        # Stars can never overtake a more relevant result, regardless of their quantity.
        return [relevance.desc(), stars.desc(), *stable]


def terms(value: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\w+", value.lower(), flags=re.UNICODE)))


def contains(column: Any, value: str) -> Any:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.like(f"%{escaped}%", escape="\\")


def match(vector: Any, plain: Any, term: str) -> Any:
    return or_(
        vector.op("@@")(func.plainto_tsquery(text("'simple'::regconfig"), term)),
        contains(plain, term),
    )


def snippet(value: str, tokens: list[str]) -> str:
    positions = [value.lower().find(token) for token in tokens]
    hits = [position for position in positions if position >= 0]
    start = max(0, min(hits) - 70) if hits else 0
    end = min(len(value), start + 240)
    return ("…" if start else "") + value[start:end] + ("…" if end < len(value) else "")


class PostgresSearchService:
    def retrieve(
        self,
        db: Session,
        query: SearchQuery,
        *,
        encoder: "Embedder",
        mode: Literal["semantic", "hybrid"] = "hybrid",
    ) -> dict[str, Any]:
        from app.research.retrieval import retrieve

        return retrieve(db, query, encoder, mode)

    def __init__(self, ranking: RankingService | None = None):
        self.ranking = ranking or BasicRankingService()

    def search(self, db: Session, query: SearchQuery) -> dict[str, Any]:
        tokens = terms(query.q)
        # Punctuation-only input is not an accidental request for every resource.
        if query.q.strip() and not tokens:
            return {"items": [], "total": 0}
        stats = (
            select(
                DocumentStar.document_id,
                func.count().label("stars"),
                func.count()
                .filter(DocumentStar.created_at >= now() - timedelta(days=30))
                .label("recent"),
            )
            .group_by(DocumentStar.document_id)
            .subquery()
        )
        stars, recent = func.coalesce(stats.c.stars, 0), func.coalesce(stats.c.recent, 0)
        stmt = public_documents(db).join(Course, Document.course_id == Course.id)
        stmt = stmt.outerjoin(stats, stats.c.document_id == Document.id)
        if query.starred_by:
            stmt = stmt.where(
                Document.id.in_(
                    select(DocumentStar.document_id).where(DocumentStar.user_id == query.starred_by)
                )
            )
        for field in ("course_id", "resource_type_id", "year", "file_type", "uploader_id"):
            value = getattr(query, field)
            if value is not None:
                stmt = stmt.where(getattr(Document, field) == value)
        relevance: Any = literal(0)
        for token in tokens:
            body = Document.id.in_(
                select(DocumentChunk.document_id).where(
                    match(DocumentChunk.search_vector, DocumentChunk.search_text, token)
                )
            )
            course = contains(func.lower(Course.name + " " + Course.code), token)
            meta = match(Document.search_vector, Document.search_text, token)
            stmt = stmt.where(or_(meta, course, body))
            relevance = relevance + case(
                (contains(func.lower(Document.title), token), 8),
                (course, 5),
                (contains(Document.search_text, token), 3),
                (meta, 3),
                (body, 1),
                else_=0,
            )
        if tokens:
            tsquery = func.plainto_tsquery(text("'simple'::regconfig"), " ".join(tokens))
            relevance = relevance + func.ts_rank_cd(Document.search_vector, tsquery, 32)
        # Nonempty pages and their counts share one statement snapshot.
        rows = db.execute(
            stmt.add_columns(
                stars.label("star_count"),
                recent.label("recent_star_count"),
                func.count().over().label("total"),
            )
            .order_by(*self.ranking.order(query.sort, relevance, stars, recent))
            .offset(query.offset)
            .limit(query.limit)
        ).all()
        total = (
            rows[0].total
            if rows
            else db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        # Fetch just one best matching chunk for each document on this result page.
        best: dict[uuid.UUID, Any] = {}
        if tokens and rows:
            chunk_score: Any = literal(0)
            for token in tokens:
                chunk_score = chunk_score + case(
                    (match(DocumentChunk.search_vector, DocumentChunk.search_text, token), 1),
                    else_=0,
                )
            ranked = (
                select(
                    DocumentChunk.id,
                    DocumentChunk.document_id,
                    DocumentChunk.page_number,
                    DocumentChunk.section_id,
                    DocumentChunk.text_content,
                    func.row_number()
                    .over(
                        partition_by=DocumentChunk.document_id,
                        order_by=[chunk_score.desc(), DocumentChunk.ordinal, DocumentChunk.id],
                    )
                    .label("rn"),
                )
                .where(DocumentChunk.document_id.in_([row[0].id for row in rows]), chunk_score > 0)
                .subquery()
            )
            best = {
                row.document_id: row for row in db.execute(select(ranked).where(ranked.c.rn == 1))
            }
        items = []
        for row in rows:
            doc = row[0]
            hit = best.get(doc.id)
            course_row = db.get(Course, doc.course_id)
            fallback = " · ".join(
                filter(
                    None,
                    [
                        doc.title,
                        course_row.name if course_row else "",
                        " ".join(doc.tags + doc.keywords),
                        doc.description,
                    ],
                )
            )
            items.append(
                {
                    **describe(db, doc, star_count=row.star_count),
                    "recent_star_count": row.recent_star_count,
                    "matched_snippet": snippet(hit.text_content if hit else fallback, tokens),
                    "page_number": hit.page_number if hit else None,
                    "chunk_id": str(hit.id) if hit else None,
                    "section_id": str(hit.section_id) if hit else None,
                }
            )
        return {"items": items, "total": total}


def get_search_service() -> SearchService:
    return PostgresSearchService()
