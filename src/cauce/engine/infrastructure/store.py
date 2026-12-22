"""Ejecuciones en PostgreSQL. Cada cambio de estado es un `UPDATE … WHERE estado IN (…)`:
el que no encuentra la fila en el estado esperado sabe que otro proceso ya la tomó."""

import builtins
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import DateTimeField, Exists, ExpressionWrapper, F, Min, OuterRef, Q, Value

from cauce.engine.domain.metrics import RunMetrics
from cauce.engine.domain.runs import (
    AttemptInfo,
    Claim,
    Finish,
    NewStep,
    RunFilters,
    RunInfo,
    RunSummary,
    StepHeader,
    StepInfo,
)
from cauce.engine.domain.states import (
    RUN_TRANSITIONS,
    STEP_TRANSITIONS,
    RunStatus,
    StepStatus,
    sources_of,
)
from cauce.engine.infrastructure.metrics import roll_up, run_metrics
from cauce.engine.infrastructure.models import Run, StepAttempt, StepRun
from cauce.workspaces.api import RETENTION_CHOICES


def _run_info(row: Run) -> RunInfo:
    return RunInfo(
        id=row.id,
        workspace_id=row.version.workflow.workspace_id,
        workflow_id=row.version.workflow_id,
        version_id=row.version_id,
        status=row.status,
        input=row.input,
        parent_id=row.parent_run_id,
        trigger_id=row.trigger_id,
        version_number=row.version.number,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error_code=row.error_code,
        error_message=row.error_message,
    )


def _step_info(row: StepRun) -> StepInfo:
    return StepInfo(
        id=row.id,
        run_id=row.run_id,
        node_key=row.node_key,
        status=row.status,
        attempts=row.attempts,
        output=row.output,
        stopped=row.stopped,
        error_code=row.error_code,
        error_message=row.error_message,
        started_at=row.started_at,
        finished_at=row.finished_at,
        next_attempt_at=row.next_attempt_at,
        reused=row.reuse,
    )


def _summary(row: Run) -> RunSummary:
    workflow = row.version.workflow
    return RunSummary(
        id=row.id,
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        version_number=row.version.number,
        status=row.status,
        trigger_id=row.trigger_id,
        parent_id=row.parent_run_id,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        error_code=row.error_code,
        error_message=row.error_message,
    )


def _header(row: StepRun) -> StepHeader:
    return StepHeader(
        row.id,
        row.run_id,
        row.run.version_id,
        row.node_key,
        row.status,
        row.lease_owner,
        row.attempts,
        row.output,
        row.next_attempt_at,
    )


class DjangoRunStore:
    def create(
        self,
        *,
        version_id: UUID,
        input: Any,
        idempotency_key: str | None,
        trigger_id: UUID | None,
        parent_id: UUID | None,
        now: datetime,
        deadline: datetime,
        steps: Sequence[NewStep],
    ) -> tuple[UUID, bool]:
        if idempotency_key is not None:
            existing = self._by_key(version_id, idempotency_key)
            if existing is not None:
                return existing, False
        try:
            with transaction.atomic():
                run = Run.objects.create(
                    version_id=version_id,
                    trigger_id=trigger_id,
                    parent_run_id=parent_id,
                    input=input,
                    idempotency_key=idempotency_key,
                    created_at=now,
                    deadline_at=deadline,
                )
                StepRun.objects.bulk_create(
                    StepRun(
                        run=run,
                        node_key=step.node_key,
                        remaining_deps=step.remaining_deps,
                        taken_deps=step.taken_deps,
                        reuse=step.reuse,
                        output=step.output,
                        stopped=step.stopped,
                    )
                    for step in steps
                )
        except IntegrityError:
            # Dos disparos con la misma clave a la vez: gana el primero.
            existing = self._by_key(version_id, idempotency_key) if idempotency_key else None
            if existing is None:
                raise
            return existing, False
        return run.id, True

    def _by_key(self, version_id: UUID, key: str) -> UUID | None:
        return (
            Run.objects.filter(version_id=version_id, idempotency_key=key)
            .values_list("id", flat=True)
            .first()
        )

    def run(self, run_id: UUID, workspace_id: UUID | None = None) -> RunInfo | None:
        rows = Run.objects.select_related("version__workflow").filter(id=run_id)
        if workspace_id is not None:
            rows = rows.filter(version__workflow__workspace_id=workspace_id)
        row = rows.first()
        return _run_info(row) if row else None

    def steps(self, run_id: UUID) -> builtins.list[StepInfo]:
        return [_step_info(r) for r in StepRun.objects.filter(run_id=run_id).order_by("id")]

    def header(self, step_id: UUID) -> StepHeader | None:
        row = StepRun.objects.select_related("run").filter(id=step_id).first()
        return _header(row) if row else None

    def lock(self, run_id: UUID) -> None:
        """Bloquea la ejecución hasta el fin de la transacción. Quien va a tocar varios pasos
        lo pide primero: con un solo orden de bloqueo no hay interbloqueos."""
        Run.objects.select_for_update(no_key=True).filter(id=run_id).values_list("id").first()

    def start(self, run_id: UUID, workflow_id: UUID, limit: int, now: datetime) -> bool:
        """Arranca si hay cupo. Contar y arrancar van bajo un candado por flujo: si no, dos
        disparos a la vez verían el mismo hueco y pasarían del límite."""
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [str(workflow_id)]
                )
            running = Run.objects.filter(
                version__workflow_id=workflow_id, status=RunStatus.RUNNING
            ).count()
            if running >= limit:
                return False
            sources = sources_of(RUN_TRANSITIONS, RunStatus.RUNNING)
            updated = Run.objects.filter(id=run_id, status__in=sources).update(
                status=RunStatus.RUNNING, started_at=now
            )
        return updated == 1

    def queued_runs(self, workflow_id: UUID, limit: int) -> builtins.list[UUID]:
        rows = Run.objects.filter(version__workflow_id=workflow_id, status=RunStatus.QUEUED)
        return list(rows.order_by("created_at", "id").values_list("id", flat=True)[:limit])

    def take_ready(
        self, run_id: UUID, now: datetime
    ) -> tuple[builtins.list[UUID], builtins.list[tuple[str, bool]]]:
        """Pasos con todas sus aristas resueltas y al menos una tomada. `SKIP LOCKED`: dos
        procesos que avanzan la misma ejecución nunca toman el mismo paso."""
        with transaction.atomic():
            rows = list(
                StepRun.objects.select_for_update(skip_locked=True)
                .filter(
                    run_id=run_id,
                    status=StepStatus.PENDING,
                    remaining_deps=0,
                    taken_deps__gt=0,
                )
                .only("id", "node_key", "reuse", "stopped")
            )
            fresh = [row.id for row in rows if not row.reuse]
            reused = [row for row in rows if row.reuse]
            if fresh:
                StepRun.objects.filter(id__in=fresh).update(status=StepStatus.QUEUED, queued_at=now)
            if reused:
                StepRun.objects.filter(id__in=[row.id for row in reused]).update(
                    status=StepStatus.SUCCEEDED, started_at=now, finished_at=now
                )
        return fresh, [(row.node_key, row.stopped) for row in reused]

    def claim(
        self, step_id: UUID, owner: str, now: datetime, lease_until: datetime
    ) -> Claim | None:
        with transaction.atomic():
            # Un reintento cuya espera ya pasó vuelve a la cola antes de tomarse.
            StepRun.objects.filter(
                id=step_id, status=StepStatus.RETRYING, next_attempt_at__lte=now
            ).update(status=StepStatus.QUEUED, queued_at=now, next_attempt_at=None)
            # SQL directo a propósito: con un filtro por `run__status`, Django arma
            # `id IN (SELECT …)` y PostgreSQL no revalida esa subconsulta tras esperar el
            # bloqueo, así que dos procesos podían tomar el mismo paso. `UPDATE … FROM` sí
            # vuelve a comprobar el estado de la fila bloqueada.
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE step_run AS s
                       SET status = %s,
                           lease_owner = %s,
                           lease_until = %s,
                           started_at = COALESCE(s.started_at, %s),
                           attempts = s.attempts + 1
                      FROM run AS r
                     WHERE s.id = %s AND s.status = %s
                       AND r.id = s.run_id AND r.status = %s
                 RETURNING s.run_id, s.node_key, s.attempts
                    """,
                    [
                        StepStatus.RUNNING,
                        owner,
                        lease_until,
                        now,
                        step_id,
                        StepStatus.QUEUED,
                        RunStatus.RUNNING,
                    ],
                )
                row = cursor.fetchone()
            if row is None:
                return None
            run_id, node_key, attempt = row
            StepAttempt.objects.create(step_run_id=step_id, number=attempt, started_at=now)
        return Claim(step_id, run_id, node_key, attempt, owner, now)

    def finish(self, claim: Claim, result: Finish, now: datetime) -> bool:
        """Solo escribe el intento vigente: mismo dueño y mismo número. Un intento viejo que
        revive tarde, aun en el mismo proceso, no encuentra la fila."""
        final = result.status in StepStatus.FINISHED
        waiting = result.status == StepStatus.WAITING
        sources = set(sources_of(STEP_TRANSITIONS, result.status))
        with transaction.atomic():
            updated = StepRun.objects.filter(
                id=claim.step_id,
                status__in=sources & {StepStatus.RUNNING, StepStatus.WAITING},
                lease_owner=claim.owner,
                attempts=claim.attempt,
            ).update(
                status=result.status,
                output=result.output,
                stopped=result.stopped,
                error_code=result.error_code,
                error_message=result.error_message,
                lease_owner=claim.owner if waiting else "",
                lease_until=None,
                next_attempt_at=result.next_attempt_at,
                finished_at=now if final else None,
            )
            if updated != 1:
                return False
            if waiting:
                return True  # el intento sigue abierto hasta que se cumpla la espera
            attempt = StepAttempt.objects.filter(step_run_id=claim.step_id, number=claim.attempt)
            started = attempt.values_list("started_at", flat=True).first() or claim.started
            attempt.update(
                finished_at=now,
                outcome=result.outcome,
                http_status=result.http_status,
                error=result.error_message,
                duration_ms=max(int((now - started).total_seconds() * 1000), 0),
            )
        return True

    def resolve(self, run_id: UUID, node_key: str, taken: bool) -> tuple[int, int] | None:
        """Una arista entrante menos por resolver (y una tomada más, si se tomó). Atómico:
        dos padres que terminan a la vez no liberan dos veces al hijo (ADR 0003)."""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE step_run
                   SET remaining_deps = remaining_deps - 1,
                       taken_deps = taken_deps + %s
                 WHERE run_id = %s AND node_key = %s
                   AND status = %s AND remaining_deps > 0
             RETURNING remaining_deps, taken_deps
                """,
                [1 if taken else 0, run_id, node_key, StepStatus.PENDING],
            )
            row = cursor.fetchone()
        return (row[0], row[1]) if row else None

    def skip(self, run_id: UUID, node_key: str, now: datetime) -> bool:
        updated = StepRun.objects.filter(
            run_id=run_id, node_key=node_key, status=StepStatus.PENDING, remaining_deps=0
        ).update(status=StepStatus.SKIPPED, finished_at=now)
        return updated == 1

    def open_count(self, run_id: UUID) -> int:
        return StepRun.objects.filter(run_id=run_id, status__in=StepStatus.OPEN).count()

    def close(
        self, run_id: UUID, status: str, now: datetime, code: str = "", message: str = ""
    ) -> bool:
        updated = Run.objects.filter(
            id=run_id, status__in=sources_of(RUN_TRANSITIONS, status)
        ).update(status=status, finished_at=now, error_code=code, error_message=message)
        return updated == 1

    def cancel_open(self, run_id: UUID, now: datetime) -> int:
        open_steps = StepRun.objects.filter(
            run_id=run_id, status__in=sources_of(STEP_TRANSITIONS, StepStatus.CANCELLED)
        )
        ids = list(open_steps.values_list("id", flat=True))
        cancelled = open_steps.update(
            status=StepStatus.CANCELLED,
            finished_at=now,
            lease_owner="",
            lease_until=None,
            next_attempt_at=None,
        )
        StepAttempt.objects.filter(step_run_id__in=ids, finished_at__isnull=True).update(
            finished_at=now, outcome="cancelled"
        )
        return cancelled

    def expired_leases(self, now: datetime) -> builtins.list[StepHeader]:
        rows = StepRun.objects.select_related("run").filter(
            status=StepStatus.RUNNING, lease_until__lt=now
        )
        return [_header(row) for row in rows[:200]]

    def stale_queued(self, before: datetime) -> builtins.list[UUID]:
        rows = StepRun.objects.filter(
            status=StepStatus.QUEUED, queued_at__lt=before, run__status=RunStatus.RUNNING
        )
        return list(rows.values_list("id", flat=True)[:500])

    def due_steps(self, now: datetime) -> builtins.list[UUID]:
        """Reintentos y esperas cuya hora ya llegó."""
        rows = StepRun.objects.filter(
            status__in=[StepStatus.RETRYING, StepStatus.WAITING], next_attempt_at__lte=now
        )
        return list(rows.values_list("id", flat=True)[:500])

    def stalled_runs(self) -> builtins.list[UUID]:
        """Ejecuciones en curso que nadie está avanzando: tienen un paso listo sin despachar
        o ya no les queda ninguno abierto. Pasa si el proceso muere entre guardar un paso y
        avanzar la ejecución."""
        steps = StepRun.objects.filter(run_id=OuterRef("pk"))
        ready = steps.filter(status=StepStatus.PENDING, remaining_deps=0, taken_deps__gt=0)
        rows = Run.objects.filter(status=RunStatus.RUNNING).filter(
            Exists(ready) | ~Exists(steps.filter(status__in=StepStatus.OPEN))
        )
        return list(rows.values_list("id", flat=True)[:200])

    def overdue_runs(self, now: datetime) -> builtins.list[UUID]:
        rows = Run.objects.filter(status__in=RunStatus.ACTIVE, deadline_at__lt=now)
        return list(rows.values_list("id", flat=True)[:200])

    def waiting_workflows(self) -> builtins.list[UUID]:
        rows = Run.objects.filter(status=RunStatus.QUEUED)
        return list(rows.values_list("version__workflow_id", flat=True).distinct()[:200])

    def has_active_run(self, trigger_id: UUID) -> bool:
        return Run.objects.filter(trigger_id=trigger_id, status__in=RunStatus.ACTIVE).exists()

    def has_pending_work(self) -> bool:
        """Algo que correr ahora mismo; no cuenta lo que espera una hora fija."""
        waiting = [StepStatus.RETRYING, StepStatus.WAITING]
        steps = StepRun.objects.filter(run_id=OuterRef("pk"))
        return (
            Run.objects.filter(status__in=RunStatus.ACTIVE)
            .filter(
                Exists(steps.filter(status__in=[StepStatus.QUEUED, StepStatus.RUNNING]))
                | ~Exists(steps.filter(status__in=waiting))
            )
            .exists()
        )

    def next_scheduled(self) -> datetime | None:
        rows = StepRun.objects.filter(
            status__in=[StepStatus.RETRYING, StepStatus.WAITING], next_attempt_at__isnull=False
        )
        first: datetime | None = rows.aggregate(first=Min("next_attempt_at"))["first"]
        return first

    def recent(self, workspace_id: UUID, workflow_id: UUID, limit: int) -> builtins.list[RunInfo]:
        rows = Run.objects.select_related("version__workflow").filter(
            version__workflow_id=workflow_id, version__workflow__workspace_id=workspace_id
        )
        return [_run_info(row) for row in rows.order_by("-created_at", "-id")[:limit]]

    def list_runs(
        self, workspace_id: UUID, filters: RunFilters, before: UUID | None, limit: int
    ) -> builtins.list[RunSummary]:
        """De la más nueva a la más vieja. `before` es la última fila de la página anterior."""
        rows = Run.objects.filter(version__workflow__workspace_id=workspace_id)
        if before is not None:
            last = rows.filter(id=before).values_list("created_at", flat=True).first()
            if last is None:
                return []
            rows = rows.filter(Q(created_at__lt=last) | Q(created_at=last, id__lt=before))
        if filters.statuses:
            rows = rows.filter(status__in=filters.statuses)
        if filters.workflow_id:
            rows = rows.filter(version__workflow_id=filters.workflow_id)
        if filters.since:
            rows = rows.filter(created_at__gte=filters.since)
        if filters.until:
            rows = rows.filter(created_at__lt=filters.until)
        rows = rows.select_related("version__workflow").defer("input")
        return [_summary(row) for row in rows.order_by("-created_at", "-id")[:limit]]

    def attempts(self, step_id: UUID) -> builtins.list[AttemptInfo]:
        rows = StepAttempt.objects.filter(step_run_id=step_id).order_by("number")
        return [
            AttemptInfo(
                number=row.number,
                started_at=row.started_at,
                finished_at=row.finished_at,
                outcome=row.outcome,
                http_status=row.http_status,
                error=row.error,
                duration_ms=row.duration_ms,
            )
            for row in rows
        ]

    def metrics(self, workspace_id: UUID, since: datetime) -> RunMetrics:
        return run_metrics(workspace_id, since)

    def count_since(self, workspace_id: UUID, since: datetime) -> int:
        return Run.objects.filter(
            version__workflow__workspace_id=workspace_id, created_at__gte=since
        ).count()

    @transaction.atomic
    def purge(self, now: datetime) -> int:
        """Borra las ejecuciones que pasaron el plazo de su espacio; antes suma sus totales a
        `run_daily`. Van en la misma transacción y con las filas bloqueadas: ninguna se
        cuenta dos veces ni se pierde."""
        old = list(
            Run.objects.select_for_update(skip_locked=True, of=("self",))
            # La primera condición usa el índice; la segunda aplica el plazo de cada espacio.
            .filter(finished_at__lt=now - timedelta(days=min(RETENTION_CHOICES)))
            .filter(
                finished_at__lt=ExpressionWrapper(
                    Value(now)
                    - F("version__workflow__workspace__retention_days") * Value(timedelta(days=1)),
                    output_field=DateTimeField(),
                )
            )
            .values_list("id", flat=True)[:1000]
        )
        if not old:
            return 0
        roll_up(old)
        _, by_model = Run.objects.filter(id__in=old).delete()
        return by_model.get(Run._meta.label, 0)
