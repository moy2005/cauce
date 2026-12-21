from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """Una fila de la bitácora, tal como la ven los demás módulos."""

    id: UUID
    action: str
    at: datetime
    actor_id: UUID | None
    target_type: str
    target_id: str
    ip: str | None
    metadata: dict[str, Any] = field(default_factory=dict)
