"""Única entrada pública del módulo `engine` para los demás módulos."""

from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.engine.application import runs
from cauce.engine.application.ticks import every_minute, tick
from cauce.engine.domain.metrics import DayStats, PluginStats, RunMetrics
from cauce.engine.domain.runs import (
    InputTooLargeError,
    NotPublishedError,
    QuotaExceededError,
    RunFilters,
    RunInfo,
    RunSummary,
    StepInfo,
)
from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.engine.interface import deps
from cauce.engine.interface.deps import start_background
from cauce.workspaces.api import Access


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
    return tick(deps.engine())


def has_active_run(trigger_id: UUID) -> bool:
    """¿Sigue en cola o en curso una ejecución de este disparador?"""
    return deps.store.has_active_run(trigger_id)


def next_due() -> datetime | None:
    """Cuándo necesita el motor que el servicio esté despierto; `None` si no hay nada."""
    return deps.engine().next_due()


def recent_runs(access: Access, workflow_id: UUID, limit: int = 10) -> list[RunInfo]:
    return runs.recent_runs(access, workflow_id, limit, engine=deps.engine())


def list_runs(access: Access, filters: RunFilters, *, limit: int) -> list[RunSummary]:
    return runs.list_runs(access, filters, limit=limit, engine=deps.engine())


def run_metrics(access: Access, since: datetime) -> RunMetrics:
    return runs.run_metrics(access, since, engine=deps.engine())


def run_now(access: Access, workflow_id: UUID, input: Any, *, ip: str) -> UUID:
    """Ejecución manual con la última versión publicada."""
    return runs.run_now(access, workflow_id, input, ip=ip, engine=deps.engine())


def get_run(access: Access, run_id: UUID) -> tuple[RunInfo, list[StepInfo]]:
    return runs.get_run(access, run_id, engine=deps.engine())


__all__ = [
    "DayStats",
    "InputTooLargeError",
    "NotPublishedError",
    "PluginStats",
    "QuotaExceededError",
    "RunFilters",
    "RunInfo",
    "RunMetrics",
    "RunStatus",
    "RunSummary",
    "StepInfo",
    "StepStatus",
    "every_minute",
    "get_run",
    "has_active_run",
    "list_runs",
    "next_due",
    "recent_runs",
    "reconcile",
    "run_metrics",
    "run_now",
    "start_background",
    "start_run",
]
