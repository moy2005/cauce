"""Disparadores de un flujo: webhook firmado u horario cron. Ejecutar a mano no necesita uno."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cauce.shared.domain.errors import ConflictError, DomainError
from cauce.triggers.domain.plans import describe

MAX_TRIGGERS = 20
MAX_NAME_LENGTH = 100
RETENTION_DAYS = 30


class Kind:
    WEBHOOK = "webhook"
    CRON = "cron"

    ALL = (WEBHOOK, CRON)


class SignatureMode:
    STANDARD = "standard"
    GITHUB = "github"

    ALL = (STANDARD, GITHUB)


class Overlap:
    SKIP = "skip"
    QUEUE = "queue"

    ALL = (SKIP, QUEUE)


class Actions:
    CREATED = "trigger.created"
    UPDATED = "trigger.updated"
    ENABLED = "trigger.enabled"
    DISABLED = "trigger.disabled"
    SECRET_ROTATED = "trigger.secret_rotated"  # noqa: S105 - nombre de un evento
    DELETED = "trigger.deleted"


@dataclass(frozen=True, slots=True)
class WebhookInfo:
    public_id: str
    signature_mode: str
    last_event_at: datetime | None
    last_rejected_at: datetime | None
    last_rejection: str


@dataclass(frozen=True, slots=True)
class CronInfo:
    expression: str
    timezone: str
    overlap: str
    next_fire_at: datetime | None
    last_fired_at: datetime | None
    last_skipped_at: datetime | None

    @property
    def summary(self) -> str:
        return describe(self.expression)


@dataclass(frozen=True, slots=True)
class TriggerInfo:
    id: UUID
    workspace_id: UUID
    workflow_id: UUID
    workflow_name: str
    workflow_status: str
    kind: str
    name: str
    enabled: bool
    created_at: datetime
    webhook: WebhookInfo | None = None
    cron: CronInfo | None = None


@dataclass(frozen=True, slots=True)
class Receiver:
    """Lo que hace falta para aceptar un webhook. El secreto sigue cifrado."""

    trigger_id: UUID
    workspace_id: UUID
    workflow_id: UUID
    signature_mode: str
    ciphertext: bytes


@dataclass(frozen=True, slots=True)
class DueCron:
    trigger_id: UUID
    workspace_id: UUID
    workflow_id: UUID
    expression: str
    timezone: str
    overlap: str
    next_fire_at: datetime


def secret_context(trigger_id: UUID) -> str:
    return f"webhook:{trigger_id}"


class InvalidTriggerError(DomainError):
    """Un dato del formulario no sirve. `field` dice cuál."""

    code = "invalid_trigger"
    title = "Revisa los datos del disparador."
    status = 422

    def __init__(self, field: str, detail: str) -> None:
        super().__init__(detail)
        self.field = field

    def extra(self) -> dict[str, str]:
        return {"field": self.field}


class TriggerLimitError(ConflictError):
    code = "trigger_limit"
    title = f"Un flujo puede tener hasta {MAX_TRIGGERS} arranques automáticos."


class WorkflowInactiveError(ConflictError):
    code = "workflow_inactive"
    title = "El flujo no está activo: falta publicarlo, está en pausa o archivado."


def check_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean:
        raise InvalidTriggerError("name", "Escribe un nombre.")
    if len(clean) > MAX_NAME_LENGTH:
        raise InvalidTriggerError("name", f"Puede tener hasta {MAX_NAME_LENGTH} caracteres.")
    return clean


def check_choice(field: str, value: str, options: tuple[str, ...]) -> str:
    if value not in options:
        raise InvalidTriggerError(field, "Elige una opción de la lista.")
    return value
