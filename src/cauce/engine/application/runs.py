"""Acciones de una persona sobre ejecuciones, con permisos y bitácora."""

from typing import Any
from uuid import UUID

from cauce.audit.api import record_event
from cauce.engine.application.engine import Engine
from cauce.engine.domain.events import Actions
from cauce.engine.domain.runs import NotPublishedError, RunInfo, StepInfo
from cauce.shared.api import NotFoundError
from cauce.workflows.api import current_version, workflow_info
from cauce.workspaces.api import Access, Action, authorize


def _run(access: Access, run_id: UUID, engine: Engine) -> RunInfo:
    run = engine.store.run(run_id, access.workspace.id)
    if run is None:
        raise NotFoundError
    return run


def get_run(access: Access, run_id: UUID, *, engine: Engine) -> tuple[RunInfo, list[StepInfo]]:
    authorize(access, Action.RUNS_VIEW)
    run = _run(access, run_id, engine)
    return run, engine.store.steps(run.id)


def recent_runs(access: Access, workflow_id: UUID, limit: int, *, engine: Engine) -> list[RunInfo]:
    authorize(access, Action.RUNS_VIEW)
    if workflow_info(access.workspace.id, workflow_id) is None:
        raise NotFoundError
    return engine.store.recent(access.workspace.id, workflow_id, limit)


def run_now(access: Access, workflow_id: UUID, input: Any, *, ip: str, engine: Engine) -> UUID:
    """Ejecución manual con la última versión publicada."""
    authorize(access, Action.RUNS_EXECUTE)
    workflow = workflow_info(access.workspace.id, workflow_id)
    if workflow is None:
        raise NotFoundError
    if workflow.status == "archived":
        raise NotPublishedError("El flujo está archivado. Restáuralo para ejecutarlo.")
    version = current_version(access.workspace.id, workflow_id)
    if version is None:
        raise NotPublishedError
    run_id, _ = engine.start(version.version_id, input)
    _record(Actions.STARTED, access, run_id, ip, version=str(version.number))
    return run_id


def cancel_run(access: Access, run_id: UUID, *, ip: str, engine: Engine) -> None:
    authorize(access, Action.RUNS_CANCEL)
    run = _run(access, run_id, engine)
    engine.cancel(run.id)
    _record(Actions.CANCELLED, access, run.id, ip)


def retry_run(access: Access, run_id: UUID, *, ip: str, engine: Engine) -> UUID:
    """Reintentar desde el fallo: devuelve la ejecución nueva."""
    authorize(access, Action.RUNS_RETRY)
    run = _run(access, run_id, engine)
    child = engine.retry(run.id)
    _record(Actions.RETRIED, access, child, ip, parent=str(run.id))
    return child


def _record(action: str, access: Access, run_id: UUID, ip: str, **metadata: str) -> None:
    record_event(
        action,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="run",
        target_id=str(run_id),
        metadata=metadata,
        ip=ip or None,
    )
