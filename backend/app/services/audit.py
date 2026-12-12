from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.operations import AuditLog


def record_audit(
    session: AsyncSession,
    *,
    action: str,
    entity_type: str,
    actor: str | None = None,
    entity_id: str | None = None,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_state=before_state,
            after_state=after_state,
            ip_address=ip_address,
        )
    )
