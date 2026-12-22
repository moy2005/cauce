"""Única entrada pública del módulo `engine` para los demás módulos."""

from typing import Any
from uuid import UUID

from cauce.engine.domain.runs import InputTooLargeError, NotPublishedError, RunInfo, StepInfo
from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.engine.interface import deps


def start_run(
    version_id: UUID,
    input: Any,
    *,
    idempotency_key: str | None = None,
    trigger_id: UUID | None = None,
) -> tuple[UUID, bool]:
    """Para los disparadores (fase 8). Con la misma clave de idempotencia devuelve la
    ejecución que ya existía y `False`."""
    return deps.engine().start(
        version_id, input, idempotency_key=idempotency_key, trigger_id=trigger_id
    )


def reconcile() -> dict[str, int]:
    """Lo que hace el reconciliador cada minuto; también al despertar el servicio."""
    return deps.engine().reconcile()


__all__ = [
    "InputTooLargeError",
    "NotPublishedError",
    "RunInfo",
    "RunStatus",
    "StepInfo",
    "StepStatus",
    "reconcile",
    "start_run",
]
