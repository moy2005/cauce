"""Acciones de una persona sobre ejecuciones, con permisos y bitácora."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.audit.api import record_event
from cauce.engine.application.engine import Engine
from cauce.engine.application.replay import StepInput, edges_taken, step_input
from cauce.engine.domain.events import Actions
from cauce.engine.domain.metrics import RunMetrics
from cauce.engine.domain.routing import Route
from cauce.engine.domain.runs import (
    AttemptInfo,
    NotPublishedError,
    RunFilters,
    RunInfo,
    RunSummary,
    StepInfo,
)
from cauce.plugins.api import TRIGGER
from cauce.shared.api import NotFoundError
from cauce.workflows.api import Definition, NodeSpec, current_version, workflow_info
from cauce.workspaces.api import Access, Action, authorize


def _run(access: Access, run_id: UUID, engine: Engine) -> RunInfo:
    run = engine.store.run(run_id, access.workspace.id)
    if run is None:
        raise NotFoundError
    return run


def get_run(access: Access, run_id: UUID, *, engine: Engine) -> tuple[RunInfo, list[StepInfo]]:
    """La ejecución y sus pasos, en el orden de la definición. El id no sirve para ordenar:
    todos los pasos nacen en el mismo milisegundo."""
    authorize(access, Action.RUNS_VIEW)
    run = _run(access, run_id, engine)
    position = {key: index for index, key in enumerate(engine.plan(run.version_id).nodes)}
    steps = sorted(engine.store.steps(run.id), key=lambda step: position[step.node_key])
    return run, steps


def recent_runs(access: Access, workflow_id: UUID, limit: int, *, engine: Engine) -> list[RunInfo]:
    authorize(access, Action.RUNS_VIEW)
    if workflow_info(access.workspace.id, workflow_id) is None:
        raise NotFoundError
    return engine.store.recent(access.workspace.id, workflow_id, limit)


def list_runs(
    access: Access,
    filters: RunFilters,
    *,
    before: UUID | None = None,
    limit: int,
    engine: Engine,
) -> list[RunSummary]:
    authorize(access, Action.RUNS_VIEW)
    return engine.store.list_runs(access.workspace.id, filters, before, limit)


def run_metrics(access: Access, since: datetime, *, engine: Engine) -> RunMetrics:
    authorize(access, Action.RUNS_VIEW)
    return engine.store.metrics(access.workspace.id, since)


@dataclass(frozen=True, slots=True)
class StepDetail:
    """Todo lo que muestra el panel de un paso."""

    step: StepInfo
    node: NodeSpec
    input: StepInput
    attempts: list[AttemptInfo]


@dataclass(frozen=True, slots=True)
class RunDetail:
    run: RunInfo
    definition: Definition
    steps: list[StepInfo]
    routes: Mapping[str, tuple[Route, ...]]

    def edges_taken(self) -> dict[tuple[str, str, str], bool]:
        return edges_taken(self.run, self.steps, self.routes)


def run_detail(access: Access, run_id: UUID, *, engine: Engine) -> RunDetail:
    run, steps = get_run(access, run_id, engine=engine)
    plan = engine.plan(run.version_id)
    return RunDetail(run, plan.version.definition, steps, plan.outgoing)


def step_detail(detail: RunDetail, key: str, *, engine: Engine) -> StepDetail:
    """Un paso de un `RunDetail`, que ya pasó por los permisos."""
    step = next((item for item in detail.steps if item.node_key == key), None)
    node = detail.definition.node(key)
    if step is None or node is None:
        raise NotFoundError
    if node.plugin == TRIGGER:
        shown = StepInput(detail.run.input, rendered=True)
    else:
        ran = step.attempts > 0 or step.reused
        shown = step_input(detail.run, detail.steps, node, ran)
    return StepDetail(step, node, shown, engine.store.attempts(step.id))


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
