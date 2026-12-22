"""Datos de una ejecución y sus errores."""

from dataclasses import dataclass
from datetime import datetime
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
RETENTION_DAYS = 30
TRUNCATED = "_truncado"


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
