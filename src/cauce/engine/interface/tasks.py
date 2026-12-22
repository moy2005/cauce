"""Tareas de Celery: solo despiertan al motor; el estado vive en PostgreSQL."""

from uuid import UUID

from celery import shared_task

from cauce.engine.application.ticks import tick
from cauce.engine.infrastructure.dispatch import EXECUTE_STEP, RECONCILE
from cauce.engine.interface import deps


@shared_task(name=EXECUTE_STEP, ignore_result=True)
def execute_step(step_id: str) -> None:
    deps.execute(UUID(step_id))


@shared_task(name=RECONCILE, ignore_result=True)
def reconcile() -> dict[str, int]:
    return tick(deps.engine())
