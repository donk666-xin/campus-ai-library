import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def record_audit(
    db: Session,
    actor_id: uuid.UUID | None,
    action: str,
    target_id: str,
    request_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    # Callers supply explicit non-secret fields, never request bodies or credentials.
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            target_id=target_id,
            request_id=request_id,
            details=details or {},
        )
    )
