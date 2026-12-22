"""Disparar los horarios vencidos. Corre cada minuto y al despertar el servicio."""

from datetime import UTC, datetime
from uuid import UUID

import structlog
from django.db import transaction

from cauce.engine.api import has_active_run, start_run
from cauce.triggers.application.ports import TriggerStore
from cauce.triggers.domain.schedules import last_fire, next_fire
from cauce.triggers.domain.triggers import DueCron, Overlap
from cauce.workflows.api import current_version, workflow_info

log = structlog.get_logger("cauce.triggers")

MAX_PER_TICK = 200


def fire_due(now: datetime, *, store: TriggerStore) -> int:
    """Cuántas ejecuciones arrancó. Dos procesos a la vez no disparan el mismo horario: cada
    uno toma filas distintas, y la clave de idempotencia es la hora programada."""
    fired = 0
    for _ in range(MAX_PER_TICK):
        with transaction.atomic():
            due = store.take_due(now)
            if due is None:
                break
            # Si el servicio durmió varios turnos, solo cuenta el último.
            slot = last_fire(due.expression, due.timezone, now) or due.next_fire_at
            slot = max(slot, due.next_fire_at)
            upcoming = next_fire(due.expression, due.timezone, now)
            run_id = _fire(due, slot)
            store.advance_cron(
                due.trigger_id,
                upcoming,
                fired_at=slot if run_id else None,
                skipped_at=None if run_id else slot,
            )
            fired += run_id is not None
    return fired


def _fire(due: DueCron, slot: datetime) -> UUID | None:
    workflow = workflow_info(due.workspace_id, due.workflow_id)
    version = current_version(due.workspace_id, due.workflow_id)
    if workflow is None or workflow.status != "active" or version is None:
        return None
    if due.overlap == Overlap.SKIP and has_active_run(due.trigger_id):
        log.info("schedule_skipped", trigger=str(due.trigger_id), slot=slot.isoformat())
        return None
    try:
        with transaction.atomic():
            run_id, _ = start_run(
                version.version_id,
                {"scheduled_for": slot.isoformat(), "timezone": due.timezone},
                idempotency_key=f"cron:{due.trigger_id}:{slot.astimezone(UTC).isoformat()}",
                trigger_id=due.trigger_id,
            )
    except Exception:
        # Un horario que falla avanza igual: si no, bloquearía a los demás cada minuto.
        log.exception("schedule_failed", trigger=str(due.trigger_id))
        return None
    return run_id
