"""Pantallas de ejecuciones: lista con filtros y detalle con el grafo en vivo (ADR 0009).

Mientras una ejecución está activa, la página pide `run_live` cada 1.5 s. Si nada cambió
desde lo que ya muestra, la respuesta es 204 y la página queda intacta; si cambió, llegan
solo los fragmentos. Al terminar, el sondeo no se vuelve a armar.
"""

import json
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.engine.application import runs
from cauce.engine.application.runs import RunDetail
from cauce.engine.domain.runs import (
    RunFilters,
    RunFinishedError,
    RunNotRetryableError,
    StepInfo,
)
from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.engine.interface import deps
from cauce.plugins.api import PLUGINS
from cauce.shared.api import NotFoundError
from cauce.shared.interface.request_meta import client_ip
from cauce.shared.templatetags.ui import duration, status_meta
from cauce.workflows.api import NodeState, draw_graph, list_workflows, workflow_info
from cauce.workspaces.api import Access, Action, workspace_view

PAGE = 30
MAX_SHOWN_CHARS = 64 * 1024
POLL_MS = 1500
# Si solo queda esperar (un «Esperar» o un reintento agendado), basta con mirar de vez en cuando.
IDLE_POLL_MS = 5000
STATUS_CHOICES = [("", "Todos")] + [(s, status_meta(s).label) for s in RunStatus.ALL]
OUTCOMES = {
    "succeeded": "Completado",
    "stopped": "No pasó el filtro",
    "failed": "Falló",
    "retry": "Falló; se reintenta",
    "lost": "El proceso dejó de responder",
    "cancelled": "Cancelado",
}


def _url(name: str, access: Access, **kwargs: Any) -> str:
    return reverse(f"engine:{name}", kwargs={"slug": access.workspace.slug, **kwargs})


# Lista


def _day(raw: str) -> date | None:
    """Fecha del filtro; lanza `ValueError` si no es una fecha."""
    return date.fromisoformat(raw) if raw else None


def _midnight(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


def _filters(data: dict[str, str]) -> tuple[RunFilters, dict[str, str]]:
    """Un filtro con un valor inválido no se aplica y muestra su error."""
    errors: dict[str, str] = {}
    status = data["estado"]
    if status and status not in RunStatus.ALL:
        errors["estado"], status = "Elige un estado de la lista.", ""
    workflow_id: UUID | None = None
    if data["flujo"]:
        try:
            workflow_id = UUID(data["flujo"])
        except ValueError:
            errors["flujo"] = "Elige un flujo de la lista."
    days: dict[str, datetime | None] = {}
    for name, extra in (("desde", 0), ("hasta", 1)):
        try:
            day = _day(data[name])
            days[name] = _midnight(day + timedelta(days=extra)) if day else None
        except (ValueError, OverflowError):
            errors[name], days[name] = "Escribe una fecha válida.", None
    since, until = days["desde"], days["hasta"]
    if since and until and since >= until:
        errors["hasta"], until = "Debe ser igual o posterior a «Desde».", None
    return RunFilters((status,) if status else (), workflow_id, since, until), errors


@workspace_view(Action.RUNS_VIEW)
def run_list(request: HttpRequest, access: Access) -> HttpResponse:
    data = {name: request.GET.get(name, "") for name in ("estado", "flujo", "desde", "hasta")}
    try:
        before = UUID(request.GET["antes"]) if "antes" in request.GET else None
    except ValueError as invalid:
        raise Http404 from invalid
    filters, errors = _filters(data)
    found = runs.list_runs(access, filters, before=before, limit=PAGE + 1, engine=deps.engine())
    items = found[:PAGE]
    workflow = (
        workflow_info(access.workspace.id, filters.workflow_id) if filters.workflow_id else None
    )
    active = {name: value for name, value in data.items() if value}
    older = urlencode({**active, "antes": str(items[-1].id)}) if len(found) > PAGE else ""
    context = {
        "access": access,
        "rows": items,
        "workflow": workflow,
        "values": data,
        "errors": errors,
        "filtered": bool(active),
        "older": older,
        "newest": urlencode(active) if before else None,
        "status_choices": STATUS_CHOICES,
        "workflow_choices": [("", "Todos")]
        + [(str(w.id), w.name) for w in list_workflows(access.workspace.id)],
    }
    return render(request, "engine/runs.html", context)


# Detalle


def _state(step: StepInfo) -> NodeState:
    meta = status_meta(step.status)
    text = meta.label
    if step.reused:
        text = "Reutilizado"
    elif step.stopped:
        text = "No pasó el filtro"
    if step.status in {StepStatus.RUNNING, StepStatus.RETRYING} and step.attempts > 1:
        text += f" · intento {step.attempts}"
    elif step.attempts and step.duration is not None:
        text += f" · {duration(step.duration)}"
    return NodeState(meta.tone, meta.icon, text)


def _pretty(value: Any) -> dict[str, Any]:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    return {"text": text[:MAX_SHOWN_CHARS], "cut": len(text) > MAX_SHOWN_CHARS}


def _mark(detail: RunDetail) -> str:
    """Huella de lo que cambia mientras corre: si es la misma, no hay nada que redibujar."""
    seen = [(s.node_key, s.status, s.attempts, s.next_attempt_at) for s in detail.steps]
    return sha256(repr((detail.run.status, seen)).encode()).hexdigest()[:16]


def _step_panel(detail: RunDetail, key: str) -> dict[str, Any] | None:
    if not key:
        # Lo primero que se quiere ver es qué falló.
        failed = [s.node_key for s in detail.steps if s.status == StepStatus.FAILED]
        if not failed:
            return None
        key = failed[0]
    try:
        found = runs.step_detail(detail, key, engine=deps.engine())
    except NotFoundError as missing:
        raise Http404 from missing
    plugin = PLUGINS.get(found.node.plugin)
    return {
        "step": found.step,
        "state": _state(found.step),
        "plugin": plugin.label if plugin else found.node.plugin,
        "is_root": found.node.plugin == "trigger",
        "max_attempts": found.node.retry_max + 1,
        "input": found.input,
        "input_text": _pretty(found.input.value),
        "output_text": _pretty(found.step.output) if found.step.output is not None else None,
        "attempts": [
            {"info": item, "outcome": OUTCOMES.get(item.outcome, "En curso")}
            for item in found.attempts
        ],
    }


def _detail(access: Access, run_id: UUID) -> RunDetail:
    try:
        return runs.run_detail(access, run_id, engine=deps.engine())
    except NotFoundError as missing:
        raise Http404 from missing


def _poll_ms(steps: Sequence[StepInfo], now: datetime) -> int:
    """Despacio solo si todo lo que falta tiene hora de continuar. Entre un paso y el
    siguiente hay un instante sin ninguno en curso, y ahí también hay que mirar seguido."""
    if any(s.status in {StepStatus.QUEUED, StepStatus.RUNNING} for s in steps):
        return POLL_MS
    times = [s.next_attempt_at for s in steps if s.next_attempt_at and not s.finished_at]
    if not times:
        return POLL_MS
    left = int((min(times) - now).total_seconds() * 1000)
    return max(POLL_MS, min(left, IDLE_POLL_MS))


def _context(access: Access, detail: RunDetail, key: str) -> dict[str, Any]:
    run = detail.run
    active = run.status in RunStatus.ACTIVE
    page = _url("run", access, run_id=run.id)
    panel = _step_panel(detail, key)
    selected = panel["step"].node_key if panel else ""
    workflow = workflow_info(access.workspace.id, run.workflow_id)
    name = workflow.name if workflow else ""
    plugins = {n.key: PLUGINS[n.plugin].label for n in detail.definition.nodes}
    return {
        "access": access,
        "run": run,
        "workflow_name": name,
        "active": active,
        "can_cancel": active and access.can(Action.RUNS_CANCEL),
        "can_retry": run.status in RunStatus.RETRYABLE and access.can(Action.RUNS_RETRY),
        "done": sum(s.status in StepStatus.FINISHED for s in detail.steps),
        "total": len(detail.steps),
        "steps": [
            {"step": s, "plugin": plugins[s.node_key], "state": _state(s)} for s in detail.steps
        ],
        "panel": panel,
        "graph": draw_graph(
            detail.definition,
            states={s.node_key: _state(s) for s in detail.steps},
            edges_taken=detail.edges_taken(),
            selected=selected,
            href=lambda node: f"{page}?{urlencode({'paso': node})}#paso",
            link_label="Ver el paso",
        ),
        "graph_title": f"Ejecución de «{name}»",
        "poll_url": _url("live", access, run_id=run.id)
        + "?"
        + urlencode({"visto": _mark(detail), "paso": key}),
        "poll_ms": _poll_ms(detail.steps, deps.engine().now()),
    }


@workspace_view(Action.RUNS_VIEW)
def run_detail(request: HttpRequest, access: Access, run_id: UUID) -> HttpResponse:
    context = _context(access, _detail(access, run_id), request.GET.get("paso", ""))
    return render(request, "engine/run.html", context)


@workspace_view(Action.RUNS_VIEW)
def run_live(request: HttpRequest, access: Access, run_id: UUID) -> HttpResponse:
    """Los fragmentos que cambiaron desde `?visto=`, o 204 si no cambió nada."""
    detail = _detail(access, run_id)
    if request.GET.get("visto") == _mark(detail):
        return HttpResponse(status=204)
    context = _context(access, detail, request.GET.get("paso", ""))
    return render(request, "engine/_live.html", context)


# Acciones


@workspace_view(Action.RUNS_CANCEL, methods=("POST",))
def cancel(request: HttpRequest, access: Access, run_id: UUID) -> HttpResponse:
    try:
        runs.cancel_run(access, run_id, ip=client_ip(request), engine=deps.engine())
    except NotFoundError as missing:
        raise Http404 from missing
    except RunFinishedError as late:
        messages.error(request, late.detail)
    else:
        messages.success(request, "Cancelamos la ejecución. Los pasos pendientes no corren.")
    return redirect(_url("run", access, run_id=run_id))


@workspace_view(Action.RUNS_RETRY, methods=("POST",))
def retry(request: HttpRequest, access: Access, run_id: UUID) -> HttpResponse:
    try:
        child = runs.retry_run(access, run_id, ip=client_ip(request), engine=deps.engine())
    except NotFoundError as missing:
        raise Http404 from missing
    except RunNotRetryableError as invalid:
        messages.error(request, invalid.detail)
        return redirect(_url("run", access, run_id=run_id))
    messages.success(request, "Lo estamos intentando otra vez. Lo que ya salió bien no se repite.")
    return redirect(_url("run", access, run_id=child))
