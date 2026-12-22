"""Datos de una ejecución y sus errores."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from cauce.shared.domain.errors import ConflictError, DomainError

MAX_OUTPUT_BYTES = 64 * 1024
MAX_INPUT_BYTES = 256 * 1024
MAX_RUN_SECONDS = 60 * 60
# Margen sobre el tiempo límite del paso antes de darlo por perdido (worker muerto).
LEASE_GRACE_S = 60
# Un paso en cola más de esto se vuelve a despachar (el aviso pudo perderse).
REQUEUE_AFTER_S = 120
QUOTA_WINDOW = timedelta(days=1)
TRUNCATED = "_truncado"


def _between(start: datetime | None, end: datetime | None) -> timedelta | None:
    return end - start if start and end else None


@dataclass(frozen=True, slots=True)
class RunInfo:
    id: UUID
    workspace_id: UUID
    workflow_id: UUID
    version_id: UUID
    status: str
    input: Any
    parent_id: UUID | None
    trigger_id: UUID | None
    version_number: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str
    error_message: str

    @property
    def duration(self) -> timedelta | None:
        return _between(self.started_at, self.finished_at)


@dataclass(frozen=True, slots=True)
class StepInfo:
    id: UUID
    run_id: UUID
    node_key: str
    status: str
    attempts: int
    output: Any
    stopped: bool
    error_code: str
    error_message: str
    started_at: datetime | None
    finished_at: datetime | None
    next_attempt_at: datetime | None = None
    reused: bool = False  # la salida viene de la ejecución que se reintentó

    @property
    def duration(self) -> timedelta | None:
        return _between(self.started_at, self.finished_at)


@dataclass(frozen=True, slots=True)
class AttemptInfo:
    number: int
    started_at: datetime
    finished_at: datetime | None
    outcome: str
    http_status: int | None
    error: str
    duration_ms: int | None


@dataclass(frozen=True, slots=True)
class RunSummary:
    """Una fila de la lista: sin la entrada, que puede pesar hasta 256 KB."""

    id: UUID
    workflow_id: UUID
    workflow_name: str
    version_number: int | None
    status: str
    trigger_id: UUID | None
    parent_id: UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str
    error_message: str

    @property
    def duration(self) -> timedelta | None:
        return _between(self.started_at, self.finished_at)


@dataclass(frozen=True, slots=True)
class RunFilters:
    statuses: tuple[str, ...] = ()  # vacío: todos
    workflow_id: UUID | None = None
    since: datetime | None = None
    until: datetime | None = None  # sin incluirlo


class RunNotRetryableError(ConflictError):
    code = "run_not_retryable"
    title = "Solo se reintenta una ejecución que falló, se canceló o se pasó de tiempo."


class RunFinishedError(ConflictError):
    code = "run_finished"
    title = "La ejecución ya terminó."


class NotPublishedError(ConflictError):
    code = "not_published"
    title = "El flujo no tiene una versión publicada."


class InputTooLargeError(DomainError):
    code = "input_too_large"
    title = "Los datos de entrada pasan de 256 KB."
    status = 413


@dataclass(frozen=True, slots=True)
class NewStep:
    node_key: str
    remaining_deps: int
    taken_deps: int
    reuse: bool = False
    output: Any = None
    stopped: bool = False


@dataclass(frozen=True, slots=True)
class StepHeader:
    id: UUID
    run_id: UUID
    version_id: UUID
    node_key: str
    status: str
    lease_owner: str
    attempts: int
    output: Any = None  # la salida guardada de un paso en espera
    due_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Claim:
    step_id: UUID
    run_id: UUID
    node_key: str
    attempt: int
    owner: str
    started: datetime


@dataclass(frozen=True, slots=True)
class Finish:
    """Cómo cierra un intento. `status` es el nuevo estado del paso."""

    status: str
    outcome: str
    output: Any = None
    stopped: bool = False
    error_code: str = ""
    error_message: str = ""
    http_status: int | None = None
    next_attempt_at: datetime | None = None


class QuotaExceededError(DomainError):
    """429: el buzón de webhooks conserva el mensaje y lo reintenta hasta 24 horas."""

    code = "quota_exceeded"
    title = "El espacio llegó a su tope de ejecuciones en 24 horas. Inténtalo más tarde."
    status = 429
