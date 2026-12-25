"""Pantallas de disparadores y ejecución manual."""

import json
from typing import Any
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.engine.api import InputTooLargeError, NotPublishedError, recent_runs, run_now
from cauce.plugins.api import TRIGGER
from cauce.shared.api import NotFoundError, RowsError, from_rows, to_rows
from cauce.shared.interface.request_meta import client_ip
from cauce.triggers.application import triggers
from cauce.triggers.domain.plans import (
    EVERY_HOURS,
    WEEK,
    Every,
    Plan,
    PlanError,
    from_cron,
    to_cron,
)
from cauce.triggers.domain.schedules import timezones, upcoming
from cauce.triggers.domain.triggers import (
    MAX_TRIGGERS,
    InvalidTriggerError,
    Kind,
    Overlap,
    SignatureMode,
    TriggerInfo,
    TriggerLimitError,
)
from cauce.triggers.interface import deps
from cauce.workflows.api import WorkflowInfo, current_version
from cauce.workspaces.api import Access, Action, workspace_view

SECRET_KEY = "_new_webhook_secret"  # noqa: S105 - nombre de la llave de sesión
MODE_CHOICES = [
    (SignatureMode.STANDARD, "Cualquier programa"),
    (SignatureMode.GITHUB, "GitHub"),
]
OVERLAP_CHOICES = [
    (Overlap.SKIP, "Saltar ese turno"),
    (Overlap.QUEUE, "Ejecutar de todos modos"),
]
EVERY_CHOICES = [
    (Every.HOURS, "Cada cierto número de horas"),
    (Every.DAY, "Todos los días"),
    (Every.WEEK, "Ciertos días de la semana"),
    (Every.MONTH, "Una vez al mes"),
    (Every.CUSTOM, "Horario avanzado"),
]
HOURS_CHOICES = [(str(h), "Cada hora" if h == 1 else f"Cada {h} horas") for h in EVERY_HOURS]
MONTH_DAYS = [(str(day), str(day)) for day in range(1, 32)]


def _url(name: str, access: Access, **kwargs: Any) -> str:
    return reverse(f"triggers:{name}", kwargs={"slug": access.workspace.slug, **kwargs})


def _workflow(access: Access, workflow_id: UUID) -> WorkflowInfo:
    try:
        return triggers.get_workflow(access, workflow_id)
    except NotFoundError as missing:
        raise Http404 from missing


def _trigger(access: Access, trigger_id: UUID) -> TriggerInfo:
    try:
        return triggers.get_trigger(access, trigger_id, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing


@workspace_view(Action.WORKFLOWS_VIEW)
def trigger_list(request: HttpRequest, access: Access) -> HttpResponse:
    """Todos los del espacio, o los de un flujo con `?flujo=<id>`."""
    workflow = None
    raw = request.GET.get("flujo", "")
    if raw:
        try:
            workflow = _workflow(access, UUID(raw))
        except ValueError as bad:
            raise Http404 from bad
    items = triggers.list_triggers(
        access, store=deps.store, workflow_id=workflow.id if workflow else None
    )
    context = {
        "access": access,
        "items": items,
        "workflow": workflow,
        "can_edit": access.can(Action.TRIGGERS_EDIT),
        "max_triggers": MAX_TRIGGERS,
    }
    return render(request, "triggers/list.html", context)


# Alta


def _cron_context(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "overlap_choices": OVERLAP_CHOICES,
        "timezone_choices": [(zone, zone.replace("_", " ")) for zone in timezones()],
        "every_choices": EVERY_CHOICES,
        "hours_choices": HOURS_CHOICES,
        "month_days": MONTH_DAYS,
        "week": [(str(number), name) for number, name in WEEK],
        "min_minutes": settings.SCHEDULE_MIN_MINUTES,
        "form": data,
    }


def _cron_data(request: HttpRequest) -> dict[str, Any]:
    """Lo que se escribió. Sin `every`, manda `expression`: así llega un horario ya en cron."""
    post = request.POST
    plan = Plan()
    if request.method == "POST":
        plan = Plan(
            every=post.get("every", Every.CUSTOM),
            hours=post.get("hours", ""),
            days=tuple(post.getlist("days")),
            day=post.get("day", ""),
            time=post.get("time", ""),
            expression=post.get("expression", ""),
        )
    return {
        "name": post.get("name", ""),
        "timezone": post.get("timezone", settings.TIME_ZONE),
        "overlap": post.get("overlap", Overlap.SKIP),
        "plan": plan,
    }


def _expression(plan: Plan) -> str:
    try:
        return to_cron(plan)
    except PlanError as problem:
        raise InvalidTriggerError(problem.field, problem.detail) from problem


@workspace_view(Action.TRIGGERS_EDIT, methods=("GET", "POST"))
def new_webhook(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    workflow = _workflow(access, workflow_id)
    errors: dict[str, str] = {}
    data = {
        "name": request.POST.get("name", ""),
        "signature_mode": request.POST.get("signature_mode", SignatureMode.STANDARD),
    }
    if request.method == "POST":
        try:
            info, secret = triggers.create_webhook(
                access,
                workflow_id,
                data["name"],
                data["signature_mode"],
                ip=client_ip(request),
                now=timezone.now(),
                store=deps.store,
                cipher=deps.cipher(),
            )
        except InvalidTriggerError as problem:
            errors[problem.field] = problem.detail
        except TriggerLimitError as problem:
            messages.error(request, problem.detail)
        else:
            deps.sync_edge()
            request.session[SECRET_KEY] = {"id": str(info.id), "secret": secret}
            messages.success(request, f"Creamos la conexión «{info.name}».")
            return redirect(_url("detail", access, trigger_id=info.id))
    context = {
        "access": access,
        "workflow": workflow,
        "form": data,
        "errors": errors,
        "mode_choices": MODE_CHOICES,
    }
    return render(request, "triggers/new_webhook.html", context, status=422 if errors else 200)


@workspace_view(Action.TRIGGERS_EDIT, methods=("GET", "POST"))
def new_cron(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    workflow = _workflow(access, workflow_id)
    errors: dict[str, str] = {}
    data = _cron_data(request)
    if request.method == "POST":
        try:
            info = triggers.create_cron(
                access,
                workflow_id,
                data["name"],
                _expression(data["plan"]),
                data["timezone"],
                data["overlap"],
                ip=client_ip(request),
                now=timezone.now(),
                store=deps.store,
                min_minutes=settings.SCHEDULE_MIN_MINUTES,
            )
        except InvalidTriggerError as problem:
            errors[problem.field] = problem.detail
        except TriggerLimitError as problem:
            messages.error(request, problem.detail)
        else:
            deps.sync_edge()
            messages.success(request, f"Creamos el horario «{info.name}».")
            return redirect(_url("detail", access, trigger_id=info.id))
    context = {"access": access, "workflow": workflow, "errors": errors, **_cron_context(data)}
    return render(request, "triggers/new_cron.html", context, status=422 if errors else 200)


# Detalle y cambios


def _detail(
    request: HttpRequest,
    access: Access,
    info: TriggerInfo,
    *,
    form: dict[str, Any] | None = None,
    errors: dict[str, str] | None = None,
) -> HttpResponse:
    new = request.session.get(SECRET_KEY)
    secret = None
    if new and new.get("id") == str(info.id):
        secret = request.session.pop(SECRET_KEY)["secret"]
    context: dict[str, Any] = {
        "access": access,
        "trigger": info,
        "state": "enabled" if info.enabled else "disabled",
        "can_edit": access.can(Action.TRIGGERS_EDIT),
        "secret": secret,
        "errors": errors or {},
    }
    if info.webhook:
        context |= {
            "url": deps.public_url(info.webhook.public_id),
            "mode_choices": MODE_CHOICES,
            "mode_label": dict(MODE_CHOICES)[info.webhook.signature_mode],
            "is_standard": info.webhook.signature_mode == SignatureMode.STANDARD,
            "form": form or {"name": info.name, "signature_mode": info.webhook.signature_mode},
        }
    elif info.cron:
        cron = info.cron
        context |= _cron_context(
            form
            or {
                "name": info.name,
                "plan": from_cron(cron.expression),
                "timezone": cron.timezone,
                "overlap": cron.overlap,
            }
        )
        context["zone_label"] = cron.timezone.replace("_", " ")
        context["overlap_label"] = dict(OVERLAP_CHOICES)[cron.overlap]
        context["upcoming"] = (
            upcoming(cron.expression, cron.timezone, timezone.now(), 5) if info.enabled else []
        )
    return render(request, "triggers/detail.html", context, status=422 if errors else 200)


@workspace_view(Action.WORKFLOWS_VIEW)
def detail(request: HttpRequest, access: Access, trigger_id: UUID) -> HttpResponse:
    return _detail(request, access, _trigger(access, trigger_id))


@workspace_view(Action.TRIGGERS_EDIT, methods=("POST",))
def update(request: HttpRequest, access: Access, trigger_id: UUID) -> HttpResponse:
    info = _trigger(access, trigger_id)
    data: dict[str, Any]
    if info.kind == Kind.WEBHOOK:
        data = {
            "name": request.POST.get("name", ""),
            "signature_mode": request.POST.get("signature_mode", SignatureMode.STANDARD),
        }
    else:
        data = _cron_data(request)
    try:
        if info.kind == Kind.WEBHOOK:
            triggers.update_webhook(
                access,
                trigger_id,
                data["name"],
                data["signature_mode"],
                ip=client_ip(request),
                store=deps.store,
            )
        else:
            triggers.update_cron(
                access,
                trigger_id,
                data["name"],
                _expression(data["plan"]),
                data["timezone"],
                data["overlap"],
                ip=client_ip(request),
                now=timezone.now(),
                store=deps.store,
                min_minutes=settings.SCHEDULE_MIN_MINUTES,
            )
    except InvalidTriggerError as problem:
        return _detail(request, access, info, form=data, errors={problem.field: problem.detail})
    deps.sync_edge()
    messages.success(request, "Guardamos los cambios.")
    return redirect(_url("detail", access, trigger_id=trigger_id))


@workspace_view(Action.TRIGGERS_EDIT, methods=("POST",))
def enable(request: HttpRequest, access: Access, trigger_id: UUID) -> HttpResponse:
    _trigger(access, trigger_id)
    enabled = request.POST.get("enabled") == "1"
    triggers.set_enabled(
        access,
        trigger_id,
        enabled,
        ip=client_ip(request),
        now=timezone.now(),
        store=deps.store,
    )
    deps.sync_edge()
    messages.success(
        request, "Listo: vuelve a empezar solo." if enabled else "Listo: ya no empieza solo."
    )
    return redirect(_url("detail", access, trigger_id=trigger_id))


@workspace_view(Action.TRIGGERS_EDIT, methods=("POST",))
def rotate_secret(request: HttpRequest, access: Access, trigger_id: UUID) -> HttpResponse:
    _trigger(access, trigger_id)
    try:
        info, secret = triggers.rotate_secret(
            access, trigger_id, ip=client_ip(request), store=deps.store, cipher=deps.cipher()
        )
    except InvalidTriggerError as problem:
        messages.error(request, problem.detail)
    else:
        request.session[SECRET_KEY] = {"id": str(info.id), "secret": secret}
        messages.success(request, "Creamos un secreto nuevo. El anterior ya no sirve.")
    return redirect(_url("detail", access, trigger_id=trigger_id))


@workspace_view(Action.TRIGGERS_EDIT, methods=("POST",))
def delete(request: HttpRequest, access: Access, trigger_id: UUID) -> HttpResponse:
    info = _trigger(access, trigger_id)
    triggers.delete_trigger(access, trigger_id, ip=client_ip(request), store=deps.store)
    deps.sync_edge()
    messages.success(request, f"Borramos el arranque «{info.name}».")
    return redirect(_url("list", access))


# Ejecutar a mano


def _sample(access: Access, workflow_id: UUID) -> dict[str, Any]:
    """Los datos de ejemplo del inicio, si la versión publicada los tiene."""
    version = current_version(access.workspace.id, workflow_id)
    nodes = version.definition.nodes if version else ()
    sample = next((node.config.get("sample") for node in nodes if node.plugin == TRIGGER), None)
    return sample or {}


def _posted_input(data: QueryDict) -> Any:
    """Los datos escritos en filas. También se acepta `input`, el JSON completo."""
    raw = data.get("input", "")
    if raw.strip():
        return json.loads(raw)
    pairs = zip(data.getlist("dato"), data.getlist("valor"), strict=False)
    return from_rows(pairs, nested=True)


@workspace_view(Action.RUNS_EXECUTE, methods=("GET", "POST"))
def run(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    workflow = _workflow(access, workflow_id)
    error = ""
    rows = to_rows(_sample(access, workflow_id), nested=True)
    if request.method == "POST":
        rows = list(zip(request.POST.getlist("dato"), request.POST.getlist("valor"), strict=False))
        try:
            run_id = run_now(
                access, workflow_id, _posted_input(request.POST), ip=client_ip(request)
            )
        except RowsError as problem:
            error = str(problem)
        except (ValueError, RecursionError):
            error = 'Escribe JSON válido, por ejemplo {"body": {"total": 10}}.'
        except (NotPublishedError, InputTooLargeError) as problem:
            error = problem.detail
        else:
            return redirect(
                reverse("engine:run", kwargs={"slug": access.workspace.slug, "run_id": run_id})
            )
    rows = [row for row in rows if any(row)]
    names = {
        t.id: t.name
        for t in triggers.list_triggers(access, store=deps.store, workflow_id=workflow_id)
    }
    context = {
        "access": access,
        "workflow": workflow,
        "rows": rows + [("", "")] * (1 if rows else 2),
        "error": error,
        "runs": [
            {
                "run": item,
                "origin": names.get(item.trigger_id, "Arranque borrado")
                if item.trigger_id
                else ("Reintento" if item.parent_id else "A mano"),
            }
            for item in recent_runs(access, workflow_id)
        ],
    }
    return render(request, "triggers/run.html", context, status=422 if error else 200)
