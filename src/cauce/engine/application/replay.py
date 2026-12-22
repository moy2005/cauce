"""Reconstruir qué pasó en una ejecución a partir de lo guardado, sin guardar de más.

La entrada de un paso y las aristas que se tomaron no están en la base: se vuelven a calcular
con la versión (inmutable) y las salidas de los pasos, que ya se guardaron sin secretos.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from cauce.engine.domain.routing import Outcome, Route, decide
from cauce.engine.domain.runs import RunInfo, StepInfo
from cauce.engine.domain.states import StepStatus
from cauce.templating.api import TemplateProblemError, evaluate, render_value
from cauce.workflows.api import NodeSpec


def template_data(run: RunInfo, steps: Iterable[StepInfo]) -> dict[str, Any]:
    """Lo que ven las plantillas: `trigger`, `nodes` y `run`."""
    nodes: dict[str, Any] = {}
    for step in steps:
        if step.status == StepStatus.SUCCEEDED:
            nodes[step.node_key] = {"status": step.status, "output": step.output}
        elif step.status == StepStatus.FAILED:
            error = {"code": step.error_code, "message": step.error_message}
            nodes[step.node_key] = {"status": step.status, "output": None, "error": error}
    return {"trigger": run.input, "nodes": nodes, "run": {"id": str(run.id)}}


@dataclass(frozen=True, slots=True)
class StepInput:
    value: Any
    rendered: bool  # False: el paso no ha corrido y se muestra la configuración tal cual
    problem: str = ""


def step_input(run: RunInfo, steps: Iterable[StepInfo], node: NodeSpec, ran: bool) -> StepInput:
    """La configuración del paso con sus plantillas resueltas."""
    config = dict(node.config)
    if not ran:
        return StepInput(config, rendered=False)
    try:
        return StepInput(render_value(config, template_data(run, steps)), rendered=True)
    except TemplateProblemError as error:
        return StepInput(config, rendered=False, problem=str(error))


def edges_taken(
    run: RunInfo, steps: Iterable[StepInfo], outgoing: Mapping[str, tuple[Route, ...]]
) -> dict[tuple[str, str, str], bool]:
    """Por cada conexión ya resuelta, si se tomó. Las que faltan por resolver no aparecen."""
    steps = list(steps)
    data = template_data(run, steps)

    def holds(condition: str) -> bool:
        try:
            return bool(evaluate(condition, data))
        except TemplateProblemError:
            return False

    outcomes = {
        StepStatus.SUCCEEDED: Outcome.SUCCEEDED,
        StepStatus.FAILED: Outcome.FAILED,
        StepStatus.SKIPPED: Outcome.SKIPPED,
        StepStatus.CANCELLED: Outcome.SKIPPED,
    }
    taken = {}
    for step in steps:
        outcome = Outcome.STOPPED if step.stopped else outcomes.get(step.status)
        if outcome is None:
            continue
        routes = outgoing.get(step.node_key, ())
        for route, decision in zip(routes, decide(routes, outcome, holds), strict=True):
            taken[(route.source, route.target, route.kind)] = decision.taken
    return taken
