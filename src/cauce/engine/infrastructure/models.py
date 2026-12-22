"""Ejecuciones (PLAN.md §4): PostgreSQL es la fuente de verdad; la cola solo avisa (ADR 0002)."""

from typing import ClassVar

from django.db import models
from django.db.models import Q
from django.utils import timezone

from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.shared.api import uuid7

OUTCOMES = ("succeeded", "stopped", "failed", "retry", "lost", "cancelled")


class Run(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    # El flujo y el espacio se deducen de la versión (3FN).
    version = models.ForeignKey(
        "workflows.WorkflowVersion", on_delete=models.CASCADE, related_name="runs"
    )
    # Sin FK a propósito: `triggers` está en una capa superior, y borrar un disparador no
    # borra su historial. Vacío = a mano o por comando.
    trigger_id = models.UUIDField(null=True, blank=True)
    parent_run = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="retries"
    )
    status = models.CharField(max_length=10, default=RunStatus.QUEUED)
    input = models.JSONField(default=dict)
    # NULL = sin clave: la restricción única solo aplica cuando hay una.
    idempotency_key = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    error_code = models.CharField(max_length=40, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    deadline_at = models.DateTimeField()

    class Meta:
        db_table = "run"
        verbose_name = "ejecución"
        verbose_name_plural = "ejecuciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=Q(status__in=RunStatus.ALL), name="run_status_valid"),
            models.UniqueConstraint(
                fields=["version", "idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="run_unique_idempotency_key",
            ),
            models.CheckConstraint(
                condition=Q(finished_at__isnull=True) | Q(status__in=RunStatus.FINISHED),
                name="run_finished_only_when_final",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["version", "-created_at"], name="run_version_recent"),
            models.Index(
                fields=["status", "deadline_at"],
                condition=Q(status__in=RunStatus.ACTIVE),
                name="run_active",
            ),
            # Borrar lo viejo cada minuto sin recorrer toda la tabla.
            models.Index(
                fields=["finished_at"],
                condition=Q(finished_at__isnull=False),
                name="run_finished_recent",
            ),
            # Política de solapamiento de horarios: ¿sigue corriendo la anterior?
            models.Index(
                fields=["trigger_id"],
                condition=Q(status__in=RunStatus.ACTIVE),
                name="run_active_trigger",
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class RunDaily(models.Model):
    """Totales por flujo y día de las ejecuciones ya borradas (PLAN.md §4: las métricas se
    conservan). Los de las ejecuciones vivas se calculan al vuelo."""

    pk = models.CompositePrimaryKey("workflow_id", "day")
    workflow = models.ForeignKey("workflows.Workflow", on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    succeeded = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    cancelled = models.PositiveIntegerField(default=0)
    timed_out = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "run_daily"
        verbose_name = "total diario"
        verbose_name_plural = "totales diarios"

    def __str__(self) -> str:
        return f"{self.workflow_id}:{self.day}"


class StepRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="steps")
    node_key = models.CharField(max_length=40)
    status = models.CharField(max_length=10, default=StepStatus.PENDING)
    # Aristas entrantes por resolver y cuántas de ellas se tomaron (ADR 0003).
    remaining_deps = models.PositiveSmallIntegerField(default=0)
    taken_deps = models.PositiveSmallIntegerField(default=0)
    attempts = models.PositiveSmallIntegerField(default=0)
    # Reintentar desde el fallo: el paso ya salió bien en la ejecución anterior.
    reuse = models.BooleanField(default=False)
    # Filtro que no pasó: terminó bien, pero no sigue por ninguna arista.
    stopped = models.BooleanField(default=False)
    output = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    lease_owner = models.CharField(max_length=80, blank=True, default="")
    lease_until = models.DateTimeField(null=True, blank=True)
    queued_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "step_run"
        verbose_name = "paso ejecutado"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["run", "node_key"], name="step_run_unique_node"),
            models.CheckConstraint(
                condition=Q(status__in=StepStatus.ALL), name="step_run_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=StepStatus.RUNNING) | Q(lease_until__isnull=False),
                name="step_run_running_has_lease",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            # Para el reconciliador: arrendamientos vencidos y pasos atascados en cola.
            models.Index(
                fields=["status", "lease_until"],
                condition=Q(status__in=[StepStatus.QUEUED, StepStatus.RUNNING]),
                name="step_run_open",
            ),
            models.Index(
                fields=["next_attempt_at"],
                condition=Q(status__in=[StepStatus.RETRYING, StepStatus.WAITING]),
                name="step_run_scheduled",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.run_id}:{self.node_key}"


class StepAttempt(models.Model):
    pk = models.CompositePrimaryKey("step_run_id", "number")
    step_run = models.ForeignKey(StepRun, on_delete=models.CASCADE, related_name="attempt_rows")
    number = models.PositiveSmallIntegerField()
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=10, blank=True, default="")
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    duration_ms = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "step_attempt"
        verbose_name = "intento"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=Q(number__gte=1), name="step_attempt_number_valid"),
            models.CheckConstraint(
                condition=Q(outcome="") | Q(outcome__in=OUTCOMES),
                name="step_attempt_outcome_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.step_run_id}#{self.number}"
