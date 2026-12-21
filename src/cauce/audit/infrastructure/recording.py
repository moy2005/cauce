"""Registrar y consultar la bitácora."""

from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.audit.domain.events import AuditEntry
from cauce.audit.infrastructure.models import AuditEvent


def record_event(
    action: str,
    *,
    workspace_id: UUID | None = None,
    actor_id: UUID | None = None,
    target_type: str = "",
    target_id: str = "",
    metadata: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    AuditEvent.objects.create(
        action=action,
        workspace_id=workspace_id,
        actor_id=actor_id,
        target_type=target_type,
        target_id=target_id,
        metadata=metadata or {},
        ip=ip or None,
    )


def count_events(
    action: str,
    *,
    since: datetime,
    target_type: str | None = None,
    target_id: str | None = None,
    ip: str | None = None,
) -> int:
    """Cuenta eventos recientes; sirve para limitar intentos."""
    events = AuditEvent.objects.filter(action=action, at__gte=since)
    if target_type is not None:
        events = events.filter(target_type=target_type, target_id=target_id or "")
    if ip is not None:
        events = events.filter(ip=ip)
    return events.count()


def list_events(
    workspace_id: UUID, *, limit: int = 50, before: UUID | None = None
) -> list[AuditEntry]:
    """Eventos de un espacio, del más reciente al más antiguo. `before` pagina por id (uuid7)."""
    events = AuditEvent.objects.filter(workspace_id=workspace_id)
    if before is not None:
        events = events.filter(id__lt=before)
    return [
        AuditEntry(
            id=event.id,
            action=event.action,
            at=event.at,
            actor_id=event.actor_id,
            target_type=event.target_type,
            target_id=event.target_id,
            ip=event.ip,
            metadata=event.metadata,
        )
        for event in events.order_by("-id")[:limit]
    ]
