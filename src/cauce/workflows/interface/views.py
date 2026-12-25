"""Pantallas de flujos: lista, editor por formularios con el grafo en SVG, versiones.

Cada formulario hace un solo cambio al borrador. Si el cambio rompe el grafo (por ejemplo,
cierra un ciclo), se responde 400 con el editor y los pasos culpables marcados.
"""

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.datastore.api import ensure_table
from cauce.graphs.api import Problem
from cauce.identity.api import accounts_by_id
from cauce.plugins.api import (
    PLUGINS,
    PREFIX,
    TRIGGER,
    PluginInfo,
    config_form,
    get_plugin,
    initial_values,
    parse_form,
)
from cauce.shared.api import DomainError, NotFoundError, step_name
from cauce.shared.interface.request_meta import client_ip
from cauce.vault.api import credential_summaries
from cauce.workflows.application import workflows
from cauce.workflows.domain.definition import (
    MAX_RETRIES,
    MAX_TIMEOUT_S,
    Definition,
    EdgeSpec,
    NodeSpec,
    put_edge,
    put_node,
)
from cauce.workflows.domain.errors import (
    InvalidGraphError,
    InvalidWorkflowNameError,
    NothingToPublishError,
    TooManyWorkflowsError,
    WorkflowNameTakenError,
)
from cauce.workflows.domain.examples import EXAMPLES
from cauce.workflows.domain.workflows import WorkflowInfo
from cauce.workflows.interface import deps, graph_view
from cauce.workspaces.api import Access, Action, workspace_view

ON_ERROR_CHOICES = [
    ("stop", "Detener el flujo"),
    ("continue", "Seguir con los demás pasos"),
]
KIND_CHOICES = [("success", "Si termina bien"), ("error", "Si falla")]
FIELD_OF = {
    "invalid_key": "key",
    "duplicate_key": "key",
    "missing_credential": "credential",
    "unexpected_credential": "credential",
    "unknown_credential": "credential",
    "wrong_credential": "credential",
    "invalid_config": "config",
    "config_too_large": "config",
    "invalid_retries": "retry_max",
    "invalid_timeout": "timeout_s",
    "invalid_on_error": "on_error",
}


def _url(name: str, access: Access, **kwargs: Any) -> str:
    return reverse(f"workflows:{name}", kwargs={"slug": access.workspace.slug, **kwargs})


def _workflow(access: Access, workflow_id: UUID) -> WorkflowInfo:
    try:
        return workflows.get_workflow(access, workflow_id, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing


def _credential_names(access: Access, definition: Definition) -> dict[UUID, str]:
    ids = {n.credential_id for n in definition.nodes if n.credential_id}
    return deps.credentials.names(access.workspace.id, ids) if ids else {}


# Lista y alta


@workspace_view(Action.WORKFLOWS_VIEW)
def workflow_list(request: HttpRequest, access: Access) -> HttpResponse:
    items = workflows.list_workflows(access, store=deps.store)
    context = {
        "access": access,
        "items": items,
        "can_edit": access.can(Action.WORKFLOWS_EDIT),
    }
    return render(request, "workflows/list.html", context)


@workspace_view(Action.WORKFLOWS_EDIT, methods=("GET", "POST"))
def new_workflow(request: HttpRequest, access: Access) -> HttpResponse:
    name, error = "", ""
    if request.method == "POST":
        name = request.POST.get("name", "")
        try:
            info = workflows.create_workflow(
                access, name, ip=client_ip(request), now=timezone.now(), store=deps.store
            )
        except (
            InvalidWorkflowNameError,
            TooManyWorkflowsError,
            WorkflowNameTakenError,
        ) as problem:
            error = problem.detail
        else:
            messages.success(request, f"Creamos «{info.name}». Agrega sus pasos.")
            return redirect(_url("editor", access, workflow_id=info.id))
    return render(
        request,
        "workflows/new.html",
        {"access": access, "name": name, "error": error, "examples": EXAMPLES.values()},
        status=422 if error else 200,
    )


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def use_example(request: HttpRequest, access: Access, example: str) -> HttpResponse:
    try:
        info = workflows.load_example(
            access,
            example,
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
            ensure_table=ensure_table,
        )
    except NotFoundError as missing:
        raise Http404 from missing
    except DomainError as problem:  # por ejemplo, el espacio ya tiene 50 tablas
        messages.error(request, problem.detail)
        return redirect(_url("new", access))
    messages.success(request, f"Creamos «{info.name}». Publícalo y ejecútalo para verlo correr.")
    return redirect(_url("editor", access, workflow_id=info.id))


# Editor


def _editor(
    request: HttpRequest,
    access: Access,
    workflow_id: UUID,
    *,
    rejected: list[Problem] | None = None,
    edge_form: Mapping[str, str] | None = None,
    status: int = 200,
) -> HttpResponse:
    info = _workflow(access, workflow_id)
    definition = workflows.working_definition(access, workflow_id, store=deps.store)
    can_edit = access.can(Action.WORKFLOWS_EDIT)
    pending = (
        workflows.check_for_publish(definition, access=access, credentials=deps.credentials)
        if info.has_draft or info.current_version is None
        else []
    )
    shown = rejected if rejected is not None else pending

    def href(key: str) -> str:
        return _url("node", access, workflow_id=workflow_id, key=key)

    names = _credential_names(access, definition)
    steps = [
        {
            "node": node,
            "plugin": PLUGINS[node.plugin].label if node.plugin in PLUGINS else node.plugin,
            "credential": names.get(node.credential_id) if node.credential_id else None,
            "is_root": node.plugin == TRIGGER,
        }
        for node in definition.nodes
    ]
    context = {
        "access": access,
        "workflow": info,
        "definition": definition,
        "steps": steps,
        "graph": graph_view.build(definition, problems=shown, href=href if can_edit else None),
        "graph_title": f"Grafo de «{info.name}»",
        "pending": pending,
        "rejected": rejected or [],
        "can_edit": can_edit,
        "can_pause": access.can(Action.WORKFLOWS_PAUSE),
        "can_run": access.can(Action.RUNS_EXECUTE),
        "can_see_runs": access.can(Action.RUNS_VIEW),
        "key_choices": [(key, key) for key in definition.keys],
        "kind_choices": KIND_CHOICES,
        "edge_form": edge_form or {},
    }
    return render(request, "workflows/editor.html", context, status=status)


@workspace_view(Action.WORKFLOWS_VIEW)
def editor(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    return _editor(request, access, workflow_id)


# Pasos


def _node_fields(
    request: HttpRequest, plugin: PluginInfo
) -> tuple[NodeSpec | None, dict[str, str]]:
    data, errors = request.POST, {}
    fields = config_form(plugin)
    config, config_errors = parse_form(fields, data)
    if not config_errors:
        config_errors = plugin.config_errors(config)
    for name, message in config_errors.items():
        errors["config" if name == "__all__" else PREFIX + name] = message
    numbers = {}
    for name, label, low, high in (
        ("retry_max", "Los reintentos", 0, MAX_RETRIES),
        ("timeout_s", "El tiempo límite", 1, MAX_TIMEOUT_S),
    ):
        raw = data.get(name, "").strip()
        if not raw.isdigit() or not low <= int(raw) <= high:
            errors[name] = f"{label} va de {low} a {high}."
        else:
            numbers[name] = int(raw)
    credential: UUID | None = None
    raw_credential = data.get("credential", "")
    if raw_credential:
        try:
            credential = UUID(raw_credential)
        except ValueError:
            errors["credential"] = "Elige una credencial de la lista."
    if errors:
        return None, errors
    node = NodeSpec(
        key=data.get("key", "").strip(),
        plugin=plugin.key,
        config=config,
        credential_id=credential,
        on_error=data.get("on_error", "stop"),
        retry_max=numbers["retry_max"],
        timeout_s=numbers["timeout_s"],
    )
    return node, {}


def _split(problems: list[Problem], key: str) -> tuple[dict[str, str], list[Problem]]:
    fields: dict[str, str] = {}
    general = []
    for problem in problems:
        field = FIELD_OF.get(problem.code)
        if field and key in problem.nodes and field not in fields:
            fields[field] = problem.message
        else:
            general.append(problem)
    return fields, general


def _node_form(
    request: HttpRequest,
    access: Access,
    info: WorkflowInfo,
    definition: Definition,
    plugin: PluginInfo,
    *,
    current: NodeSpec | None,
    errors: dict[str, str],
    general: list[Problem],
) -> HttpResponse:
    posted = request.method == "POST"
    source: Mapping[str, Any] = request.POST if posted else {}
    base = current or NodeSpec(key="", plugin=plugin.key)

    def value(name: str, default: Any) -> str:
        return str(source.get(name, default)) if posted else str(default)

    fields = config_form(plugin)
    shown = initial_values(fields, base.config)
    config_fields = [
        {
            "spec": spec,
            "value": source.get(spec.input_name, "") if posted else shown[spec.name],
            "error": errors.get(spec.input_name, ""),
            "options": list(spec.choices),
            "label": spec.label
            + (" (JSON)" if spec.kind == "json" and "JSON" not in spec.label else ""),
            "required": "1" if spec.required else "",
            "inputmode": "numeric" if spec.kind == "integer" else "decimal",
            "help": spec.help
            or (
                "Objeto o lista en JSON; los textos pueden usar plantillas."
                if spec.kind == "json"
                else ""
            ),
        }
        for spec in fields
    ]

    empty = "Elige una credencial" if plugin.needs_credential else "Sin credencial"
    choices = [("", empty)] + [
        (str(cid), name)
        for cid, name, _ in credential_summaries(
            access.workspace.id, providers=set(plugin.credential_providers)
        )
    ]
    others = [key for key in definition.keys if current is None or key != current.key]
    context = {
        "access": access,
        "workflow": info,
        "plugin": plugin,
        "current": current,
        "errors": errors,
        "general": general,
        "key": value("key", base.key),
        "config_fields": config_fields,
        "credential": value("credential", base.credential_id or ""),
        "credential_choices": choices,
        "on_error": value("on_error", base.on_error),
        "on_error_choices": ON_ERROR_CHOICES,
        "retry_max": value("retry_max", base.retry_max),
        "timeout_s": value("timeout_s", base.timeout_s),
        "after": value("after", others[-1] if others and current is None else ""),
        "after_choices": [("", "Sin conectar por ahora")] + [(k, k) for k in others],
        "max_retries": MAX_RETRIES,
        "max_timeout": MAX_TIMEOUT_S,
    }
    status = 400 if general and not errors else (422 if errors else 200)
    return render(request, "workflows/node_form.html", context, status=status)


@workspace_view(Action.WORKFLOWS_EDIT, methods=("GET", "POST"))
def new_node(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    info = _workflow(access, workflow_id)
    plugin = get_plugin(request.POST.get("plugin") or request.GET.get("tipo", ""))
    if plugin is None or plugin.key == TRIGGER:
        if request.method == "POST":
            raise Http404
        choices = [p for p in PLUGINS.values() if p.key != TRIGGER]
        return render(
            request,
            "workflows/plugins.html",
            {"access": access, "workflow": info, "plugins": choices},
        )
    definition = workflows.working_definition(access, workflow_id, store=deps.store)
    errors: dict[str, str] = {}
    general: list[Problem] = []
    if request.method == "POST":
        node, errors = _node_fields(request, plugin)
        if node is not None:
            after = request.POST.get("after", "")

            def change(base: Definition) -> Definition:
                updated = put_node(base, node)
                return put_edge(updated, EdgeSpec(after, node.key)) if after else updated

            try:
                workflows.edit_definition(
                    access,
                    workflow_id,
                    change,
                    now=timezone.now(),
                    store=deps.store,
                    credentials=deps.credentials,
                )
            except InvalidGraphError as invalid:
                errors, general = _split(invalid.problems, node.key)
            else:
                messages.success(request, f"Agregamos el paso «{step_name(node.key)}» al borrador.")
                return redirect(_url("editor", access, workflow_id=workflow_id))
    return _node_form(
        request, access, info, definition, plugin, current=None, errors=errors, general=general
    )


@workspace_view(Action.WORKFLOWS_EDIT, methods=("GET", "POST"))
def edit_node(request: HttpRequest, access: Access, workflow_id: UUID, key: str) -> HttpResponse:
    info = _workflow(access, workflow_id)
    definition = workflows.working_definition(access, workflow_id, store=deps.store)
    current = definition.node(key)
    if current is None:
        raise Http404
    plugin = get_plugin(current.plugin)
    if plugin is None:
        raise Http404
    errors: dict[str, str] = {}
    general: list[Problem] = []
    if request.method == "POST":
        node, errors = _node_fields(request, plugin)
        if node is not None:
            try:
                workflows.save_node(
                    access,
                    workflow_id,
                    node,
                    replacing=key,
                    now=timezone.now(),
                    store=deps.store,
                    credentials=deps.credentials,
                )
            except NotFoundError as missing:
                raise Http404 from missing
            except InvalidGraphError as invalid:
                errors, general = _split(invalid.problems, node.key)
            else:
                messages.success(
                    request, f"Guardamos el paso «{step_name(node.key)}» en el borrador."
                )
                return redirect(_url("editor", access, workflow_id=workflow_id))
    return _node_form(
        request, access, info, definition, plugin, current=current, errors=errors, general=general
    )


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def delete_node(request: HttpRequest, access: Access, workflow_id: UUID, key: str) -> HttpResponse:
    _workflow(access, workflow_id)
    try:
        workflows.delete_node(
            access,
            workflow_id,
            key,
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
    except NotFoundError as missing:
        raise Http404 from missing
    except InvalidGraphError as invalid:
        return _editor(request, access, workflow_id, rejected=invalid.problems, status=400)
    messages.success(request, f"Quitamos «{key}» y sus conexiones del borrador.")
    return redirect(_url("editor", access, workflow_id=workflow_id))


# Conexiones


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def new_edge(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    data = request.POST
    edge = EdgeSpec(
        source=data.get("source", ""),
        target=data.get("target", ""),
        kind=data.get("kind", "success"),
        condition=data.get("condition", "").strip(),
    )
    try:
        workflows.save_edge(
            access,
            workflow_id,
            edge,
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
    except InvalidGraphError as invalid:
        return _editor(
            request, access, workflow_id, rejected=invalid.problems, edge_form=data, status=400
        )
    messages.success(request, f"Conectamos «{edge.source}» con «{edge.target}».")
    return redirect(_url("editor", access, workflow_id=workflow_id) + "#conexiones")


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def delete_edge(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    data = request.POST
    identity = (data.get("source", ""), data.get("target", ""), data.get("kind", ""))
    try:
        workflows.delete_edge(
            access,
            workflow_id,
            identity,
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
    except NotFoundError as missing:
        raise Http404 from missing
    messages.success(request, f"Quitamos la conexión {identity[0]} → {identity[1]}.")
    return redirect(_url("editor", access, workflow_id=workflow_id) + "#conexiones")


# Publicación y versiones


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def publish(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    try:
        version = workflows.publish(
            access,
            workflow_id,
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
    except InvalidGraphError as invalid:
        return _editor(request, access, workflow_id, rejected=invalid.problems, status=400)
    except NothingToPublishError as nothing:
        messages.info(request, nothing.detail)
    else:
        messages.success(
            request,
            f"Publicamos la versión {version.number}. Las ejecuciones en curso siguen con la suya.",
        )
    return redirect(_url("editor", access, workflow_id=workflow_id))


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def discard_draft(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    try:
        workflows.discard_draft(access, workflow_id, ip=client_ip(request), store=deps.store)
    except NothingToPublishError as nothing:
        messages.info(request, nothing.detail)
    else:
        messages.success(request, "Descartamos el borrador: quedó la versión publicada.")
    return redirect(_url("editor", access, workflow_id=workflow_id))


@workspace_view(Action.WORKFLOWS_VIEW)
def versions(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    info = _workflow(access, workflow_id)
    items = workflows.list_versions(access, workflow_id, store=deps.store)
    people = accounts_by_id(v.published_by for v in items if v.published_by)
    rows = [
        {
            "version": item,
            "author": people[item.published_by].full_name
            if item.published_by in people
            else "Cuenta eliminada",
        }
        for item in items
    ]
    return render(
        request, "workflows/versions.html", {"access": access, "workflow": info, "rows": rows}
    )


@workspace_view(Action.WORKFLOWS_VIEW)
def version_detail(
    request: HttpRequest, access: Access, workflow_id: UUID, number: int
) -> HttpResponse:
    info = _workflow(access, workflow_id)
    try:
        version, definition = workflows.get_version(access, workflow_id, number, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing
    names = _credential_names(access, definition)
    steps = [
        {
            "node": node,
            "plugin": PLUGINS[node.plugin].label if node.plugin in PLUGINS else node.plugin,
            "credential": names.get(node.credential_id) if node.credential_id else None,
            "config": json.dumps(dict(node.config), indent=2, ensure_ascii=False),
        }
        for node in definition.nodes
    ]
    context = {
        "access": access,
        "workflow": info,
        "version": version,
        "definition": definition,
        "steps": steps,
        "graph": graph_view.build(definition),
        "graph_title": f"Grafo de «{info.name}», versión {version.number}",
    }
    return render(request, "workflows/version.html", context)


# Ajustes del flujo


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def rename(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    try:
        info = workflows.rename_workflow(
            access,
            workflow_id,
            request.POST.get("name", ""),
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
        )
    except (InvalidWorkflowNameError, WorkflowNameTakenError) as problem:
        messages.error(request, problem.detail)
    else:
        messages.success(request, f"El flujo ahora se llama «{info.name}».")
    return redirect(_url("editor", access, workflow_id=workflow_id) + "#ajustes")


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def archive(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    archived = request.POST.get("archived") == "1"
    workflows.set_archived(
        access, workflow_id, archived, ip=client_ip(request), now=timezone.now(), store=deps.store
    )
    messages.success(request, "Archivamos el flujo." if archived else "Restauramos el flujo.")
    return redirect(_url("editor", access, workflow_id=workflow_id))


@workspace_view(Action.WORKFLOWS_PAUSE, methods=("POST",))
def pause(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    _workflow(access, workflow_id)
    paused = request.POST.get("paused") == "1"
    workflows.set_paused(
        access, workflow_id, paused, ip=client_ip(request), now=timezone.now(), store=deps.store
    )
    messages.success(
        request,
        "Pausamos el flujo: sus disparadores no lo ejecutan hasta que lo reanudes."
        if paused
        else "Reanudamos el flujo.",
    )
    return redirect(_url("editor", access, workflow_id=workflow_id))


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def delete(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    info = _workflow(access, workflow_id)
    try:
        workflows.delete_workflow(access, workflow_id, ip=client_ip(request), store=deps.store)
    except DomainError as problem:  # pragma: no cover - defensivo
        messages.error(request, problem.detail)
        return redirect(_url("editor", access, workflow_id=workflow_id))
    messages.success(request, f"Borramos «{info.name}» con todas sus versiones.")
    return redirect(_url("list", access))
