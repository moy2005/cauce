"""Única entrada pública del módulo `audit` para los demás módulos."""

from cauce.audit.domain.events import AuditEntry
from cauce.audit.infrastructure.recording import count_events, list_events, record_event

__all__ = ["AuditEntry", "count_events", "list_events", "record_event"]
