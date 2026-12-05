"""Small configurable site settings and operational job views."""

import base64
import binascii
from io import BytesIO
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from PIL import Image, UnidentifiedImageError
from pydantic import Field, field_validator
from sqlalchemy import Boolean, CheckConstraint, Integer, LargeBinary, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.audit import record_audit
from app.config import Settings
from app.db import Base
from app.dependencies import DB, Auth, Config
from app.documents.models import Document, ProcessingJob
from app.permissions import require_permission
from app.schemas import StrictModel


class SiteSettings(Base):
    __tablename__ = "site_settings"
    __table_args__ = (CheckConstraint("id = 1", name="singleton_site_settings"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120))
    tagline: Mapped[str] = mapped_column(String(160), default="校园知识，共同建设")
    primary_color: Mapped[str] = mapped_column(String(7), default="#2563eb")
    registration_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    logo: Mapped[bytes | None] = mapped_column(LargeBinary)


class SiteInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    tagline: str = Field(max_length=160)
    primary_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    registration_enabled: bool

    @field_validator("name")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class LogoInput(StrictModel):
    content_base64: str = Field(min_length=1, max_length=350000)


def site_values(db: Session, settings: Settings) -> dict[str, Any]:
    # Site metadata is fetched on every visit; do not transfer the logo blob with it.
    row = db.execute(
        select(
            SiteSettings.name,
            SiteSettings.tagline,
            SiteSettings.primary_color,
            SiteSettings.registration_enabled,
            SiteSettings.logo.is_not(None).label("has_logo"),
        ).where(SiteSettings.id == 1)
    ).first()
    return {
        "name": row.name if row else settings.site_name,
        "tagline": row.tagline if row else "校园知识，共同建设",
        "primary_color": row.primary_color if row else "#2563eb",
        "registration_enabled": row.registration_enabled if row else settings.registration_enabled,
        "logo_url": "/api/v1/site/logo" if row and row.has_logo else None,
        "payment_provider": settings.payment_provider,
    }


def get_site(db: Session, settings: Settings) -> SiteSettings:
    row = db.get(SiteSettings, 1)
    if not row:
        row = SiteSettings(
            id=1, name=settings.site_name, registration_enabled=settings.registration_enabled
        )
        db.add(row)
        db.flush()
    return row


router = APIRouter(prefix="/api/v1", tags=["site administration"])


@router.get("/site/logo")
def logo(db: DB) -> Response:
    row = db.get(SiteSettings, 1)
    if not row or not row.logo:
        raise HTTPException(404, "未配置 Logo")
    return Response(
        row.logo,
        media_type="image/png",
        headers={"Content-Security-Policy": "default-src 'none'; sandbox"},
    )


@router.get("/admin/settings")
def settings(auth: Auth, db: DB, config: Config) -> dict[str, Any]:
    require_permission(db, auth.user.id, "system.manage")
    return site_values(db, config)


@router.put("/admin/settings")
def update_settings(
    data: SiteInput, auth: Auth, db: DB, config: Config, request: Request
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "system.manage")
    row = get_site(db, config)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    record_audit(
        db,
        auth.user.id,
        "system.settings.update",
        "site",
        request.state.request_id,
        data.model_dump(),
    )
    return site_values(db, config)


@router.put("/admin/settings/logo", status_code=204)
def set_logo(data: LogoInput, auth: Auth, db: DB, config: Config, request: Request) -> None:
    require_permission(db, auth.user.id, "system.manage")
    try:
        raw = base64.b64decode(data.content_base64, validate=True)
        if len(raw) > 256000:
            raise ValueError
        with Image.open(BytesIO(raw)) as source:
            if (
                source.format not in {"PNG", "JPEG", "WEBP"}
                or source.width * source.height > 4_000_000
            ):
                raise ValueError
            source.load()
            output = source.convert("RGBA")
            output.thumbnail((512, 512))
            buffer = BytesIO()
            output.save(buffer, format="PNG")
            normalized = buffer.getvalue()
        if len(normalized) > 512000:
            raise ValueError
    except (
        ValueError,
        OSError,
        binascii.Error,
        UnidentifiedImageError,
        Image.DecompressionBombError,
    ):
        raise HTTPException(
            422, "Logo 需为不超过256KB的 PNG/JPEG/WebP 图片，像素不超过400万"
        ) from None
    get_site(db, config).logo = normalized
    record_audit(db, auth.user.id, "system.logo.update", "site", request.state.request_id)


@router.delete("/admin/settings/logo", status_code=204)
def delete_logo(auth: Auth, db: DB, config: Config, request: Request) -> None:
    require_permission(db, auth.user.id, "system.manage")
    get_site(db, config).logo = None
    record_audit(db, auth.user.id, "system.logo.delete", "site", request.state.request_id)


@router.get("/admin/processing-jobs")
def processing_jobs(
    auth: Auth,
    db: DB,
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> dict[str, Any]:
    require_permission(db, auth.user.id, "document.approve")
    stmt = select(ProcessingJob, Document.title).join(
        Document, Document.id == ProcessingJob.document_id
    )
    if status:
        stmt = stmt.where(ProcessingJob.status == status)
    rows = db.execute(
        stmt.order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {
        "items": [
            {
                "id": str(r.ProcessingJob.id),
                "document_id": str(r.ProcessingJob.document_id),
                "title": r.title,
                "status": r.ProcessingJob.status,
                "stage": r.ProcessingJob.stage,
                "attempt": r.ProcessingJob.attempt,
                "error_code": r.ProcessingJob.error_code,
                "created_at": r.ProcessingJob.created_at,
            }
            for r in rows[:limit]
        ],
        "has_more": len(rows) > limit,
    }
