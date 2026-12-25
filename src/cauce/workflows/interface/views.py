"""Pantallas de flujos: lista, editor (el diagrama en SVG y un panel al lado), versiones.

Cada formulario hace un solo cambio al borrador. Si el cambio rompe el grafo (por ejemplo,
cierra un ciclo), se responde 400 con el editor y los pasos culpables marcados.
"""

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.datastore.api import ensure_table
from cauce.graphs.api import Problem, ancestors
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
    posted_rows,
    rows_for,
)
from cauce.shared.api import DomainError, NotFoundError, key_of, step_name
from cauce.shared.interface.request_meta import client_ip
from cauce.vault.api import credential_summaries
from cauce.workflows.application import workflows
from cauce.workflows.domain.definition import (
    MAX_RETRIES,
    MAX_TIMEOUT_S,
    Definition,
    EdgeSpec,
    NodeSpec,
    insert_node,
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
from cauce.workflows.interface.hints import hints_for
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
            messages.success(
                request, f"Creamos «{info.name}». Toca el + para agregar su primer paso."
            )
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
    panel: str = "steps",
    selected: str = "",
    extra: Mapping[str, Any] | None = None,
    status: int = 200,
) -> HttpResponse:
    """El diagrama con un panel al lado: la lista de pasos, elegir un paso o su formulario."""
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

    def add(after: str, before: str, kind: str) -> str:
        query = {"despues": after, "antes": before, "si": kind}
        return (
            _url("new-node", access, workflow_id=workflow_id)
            + "?"
            + urlencode({name: value for name, value in query.items() if value})
        )

    context = {
        "access": access,
        "workflow": info,
        "tab": "design",
        "steps": _steps(access, definition),
        "graph": graph_view.build(
            definition,
            problems=shown,
            href=href if can_edit else None,
            add=add if can_edit else None,
            selected=selected,
            vertical=True,
        ),
        "graph_title": f"Diagrama de «{info.name}»",
        "pending": pending,
        "rejected": rejected or [],
        "panel": panel,
        "can_edit": can_edit,
        "can_pause": access.can(Action.WORKFLOWS_PAUSE),
        "can_run": access.can(Action.RUNS_EXECUTE),
        "can_see_runs": access.can(Action.RUNS_VIEW),
        "edge_form": edge_form or {},
        **(extra or {}),
    }
    return render(request, "workflows/editor.html", context, status=status)


def _steps(access: Access, definition: Definition) -> list[dict[str, Any]]:
    names = _credential_names(access, definition)
    return [
        {
            "node": node,
            "plugin": PLUGINS[node.plugin].label if node.plugin in PLUGINS else node.plugin,
            "icon": graph_view.ICONS.get(node.plugin, "flow"),
            "credential": names.get(node.credential_id) if node.credential_id else None,
        }
        for node in definition.nodes
    ]


@workspace_view(Action.WORKFLOWS_VIEW)
def editor(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    return _editor(request, access, workflow_id)


# Pasos


def _posted_key(request: HttpRequest, current: str = "") -> str:
    """La clave del nombre escrito. Si el nombre no cambió, la clave tampoco."""
    name = request.POST.get("key", "").strip()
    return current if current and name == step_name(current) else key_of(name)


def _free_key(definition: Definition, plugin: PluginInfo) -> str:
    """Nombre que se propone para un paso nuevo: «Enviar correo», «Enviar correo 2»…"""
    base = key_of(plugin.label)
    key, number = base, 2
    while key in definition.keys:
        key, number = f"{base}_{number}", number + 1
    return key


def _node_fields(
    request: HttpRequest, plugin: PluginInfo, current: str = ""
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
            errors["credential"] = "Elige una cuenta de la lista."
    if errors:
        return None, errors
    node = NodeSpec(
        key=_posted_key(request, current),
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


def _config_fields(
    source: QueryDict | None,
    plugin: PluginInfo,
    config: Mapping[str, Any],
    errors: dict[str, str],
) -> list[dict[str, Any]]:
    """Los campos con lo que se escribió (`source`) o con lo guardado."""
    fields = config_form(plugin)
    shown = initial_values(fields, config)
    found = []
    for spec in fields:
        rows = posted_rows(spec, source) if source is not None else None
        if spec.kind == "rows":
            rows = rows if rows is not None else rows_for(spec, config.get(spec.name, spec.default))
            rows = [row for row in rows if any(row)]
            rows += [("", "")] * (1 if rows else 2)
        found.append(
            {
                "spec": spec,
                "rows": rows,
                "value": shown[spec.name] if source is None else source.get(spec.input_name, ""),
                "error": errors.get(spec.input_name, ""),
                "options": list(spec.choices),
                "required": "1" if spec.required else "",
                "inputmode": "numeric" if spec.kind == "integer" else "decimal",
                "help": spec.help or ("Uno por línea." if spec.kind == "lines" else ""),
            }
        )
    return found


def _when_choices(source: NodeSpec | None) -> list[tuple[str, str]]:
    """Cuándo sigue una conexión. Tras una pregunta de sí o no, se elige la respuesta."""
    if source is not None and source.plugin == "condition":
        return [
            ("yes", "Si la respuesta es sí"),
            ("no", "Si la respuesta es no"),
            ("success", "Con cualquier respuesta"),
            ("error", "Si falla"),
        ]
    return KIND_CHOICES


def _edge(source: str, target: str, when: str, condition: str = "") -> EdgeSpec:
    answer = f"nodes.{source}.output.result"
    if when in {"yes", "no"}:
        return EdgeSpec(source, target, condition=answer if when == "yes" else f"not {answer}")
    return EdgeSpec(source, target, when or "success", condition)


def _links(definition: Definition, key: str) -> list[dict[str, Any]]:
    """Lo que sigue después de un paso."""
    found = []
    for edge in definition.edges:
        if edge.source != key:
            continue
        label = "Si falla" if edge.kind == "error" else "Si termina bien"
        answer = f"nodes.{key}.output.result"
        known = {answer: "Si la respuesta es sí", f"not {answer}": "Si la respuesta es no"}
        plain = edge.condition in known and edge.kind == "success"
        found.append(
            {
                "edge": edge,
                "when": known[edge.condition] if plain else label,
                "condition": "" if plain else edge.condition,
            }
        )
    return found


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
    rejected: list[Problem] | None = None,
    edge_form: Mapping[str, str] | None = None,
    status: int = 0,
) -> HttpResponse:
    # `edge_form`: el POST era de una conexión, no del formulario del paso.
    posted = request.method == "POST" and edge_form is None
    source: Mapping[str, Any] = request.POST if posted else {}
    base = current or NodeSpec(key=_free_key(definition, plugin), plugin=plugin.key)

    def value(name: str, default: Any) -> str:
        return str(source.get(name, default)) if posted else str(default)

    empty = "Elige una cuenta" if plugin.needs_credential else "Sin cuenta"
    choices = [("", empty)] + [
        (str(cid), name)
        for cid, name, _ in credential_summaries(
            access.workspace.id, providers=set(plugin.credential_providers)
        )
    ]
    keys = definition.keys
    others = [key for key in keys if current is None or key != current.key]
    place = request.POST if posted else request.GET
    after = place.get("after" if posted else "despues", "")
    fixed_after = after in keys and (not posted or place.get("fixed") == "1")
    if current is None and not posted and not fixed_after:
        after = others[-1] if others else ""
    before = ancestors(keys, definition.graph_edges())
    if current is not None:
        reachable = before[current.key]
    else:
        reachable = before[after] | {after} if after in keys else frozenset[str]()
    extra = {
        "plugin": plugin,
        "plugin_icon": graph_view.ICONS.get(plugin.key, "flow"),
        "current": current,
        "is_root": plugin.key == TRIGGER,
        "errors": errors,
        "general": general,
        "name": value("key", step_name(base.key)),
        "config_fields": _config_fields(
            request.POST if posted else None, plugin, base.config, errors
        ),
        "credential": value("credential", base.credential_id or ""),
        "credential_choices": choices,
        "on_error": value("on_error", base.on_error),
        "on_error_choices": ON_ERROR_CHOICES,
        "retry_max": value("retry_max", base.retry_max),
        "timeout_s": value("timeout_s", base.timeout_s),
        "after": after,
        "fixed_after": fixed_after,
        "before": place.get("before" if posted else "antes", ""),
        "before_kind": place.get("before_kind" if posted else "si", "success"),
        "when": place.get("when", ""),
        "when_choices": _when_choices(definition.node(after) if fixed_after else None),
        "after_choices": [("", "Sin conectar por ahora")] + [(k, step_name(k)) for k in others],
        "max_retries": MAX_RETRIES,
        "max_timeout": MAX_TIMEOUT_S,
        "hints": hints_for(definition, reachable),
        "links": _links(definition, current.key) if current else [],
        "link_choices": [
            (n.key, step_name(n.key))
            for n in definition.nodes
            if n.key in others and n.plugin != TRIGGER
        ],
        "link_when_choices": _when_choices(current),
    }
    return _editor(
        request,
        access,
        info.id,
        rejected=rejected,
        edge_form=edge_form,
        panel="step",
        selected=current.key if current else "",
        extra=extra,
        status=status or (400 if general and not errors else (422 if errors else 200)),
    )


@workspace_view(Action.WORKFLOWS_EDIT, methods=("GET", "POST"))
def new_node(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    info = _workflow(access, workflow_id)
    plugin = get_plugin(request.POST.get("plugin") or request.GET.get("tipo", ""))
    if plugin is None or plugin.key == TRIGGER:
        if request.method == "POST":
            raise Http404
        place = {k: v for k, v in request.GET.items() if k in {"despues", "antes", "si"}}
        choices = [
            {
                "plugin": p,
                "icon": graph_view.ICONS.get(p.key, "flow"),
                "href": "?" + urlencode({"tipo": p.key, **place}),
            }
            for p in PLUGINS.values()
            if p.key != TRIGGER
        ]
        return _editor(request, access, workflow_id, panel="pick", extra={"plugins": choices})
    definition = workflows.working_definition(access, workflow_id, store=deps.store)
    errors: dict[str, str] = {}
    general: list[Problem] = []
    if request.method == "POST":
        node, errors = _node_fields(request, plugin)
        if node is not None:
            data = request.POST
            after, before = data.get("after", ""), data.get("before", "")

            def change(base: Definition) -> Definition:
                if after and before:
                    kind = data.get("before_kind", "success")
                    return insert_node(base, node, (after, before, kind))
                updated = put_node(base, node)
                if not after:
                    return updated
                return put_edge(updated, _edge(after, node.key, data.get("when", "")))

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
                messages.success(request, f"Agregamos «{step_name(node.key)}».")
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
        node, errors = _node_fields(request, plugin, key)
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
                messages.success(request, f"Guardamos «{step_name(node.key)}».")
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
    messages.success(request, f"Quitamos «{step_name(key)}».")
    return redirect(_url("editor", access, workflow_id=workflow_id))


# Conexiones


def _after_edge(access: Access, workflow_id: UUID, key: str) -> HttpResponse:
    return redirect(_url("node", access, workflow_id=workflow_id, key=key) + "#despues")


@workspace_view(Action.WORKFLOWS_EDIT, methods=("POST",))
def new_edge(request: HttpRequest, access: Access, workflow_id: UUID) -> HttpResponse:
    info = _workflow(access, workflow_id)
    data = request.POST
    edge = _edge(
        data.get("source", ""),
        data.get("target", ""),
        data.get("kind", "success"),
        data.get("condition", "").strip(),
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
        definition = workflows.working_definition(access, workflow_id, store=deps.store)
        source = definition.node(edge.source)
        plugin = get_plugin(source.plugin) if source else None
        if source is None or plugin is None:
            return _editor(request, access, workflow_id, rejected=invalid.problems, status=400)
        return _node_form(
            request,
            access,
            info,
            definition,
            plugin,
            current=source,
            errors={},
            general=[],
            rejected=invalid.problems,
            edge_form=data,
            status=400,
        )
    messages.success(
        request, f"Después de «{step_name(edge.source)}» sigue «{step_name(edge.target)}»."
    )
    return _after_edge(access, workflow_id, edge.source)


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
    messages.success(request, f"«{step_name(identity[1])}» ya no sigue de este paso.")
    return _after_edge(access, workflow_id, identity[0])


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
            f"Publicamos los cambios (versión {version.number}). Ya puedes ejecutarlo.",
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
        messages.success(request, "Descartamos los cambios sin publicar.")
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
        request,
        "workflows/versions.html",
        {"access": access, "workflow": info, "rows": rows, "tab": "versions"},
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
    steps = [
        {**step, "config": json.dumps(dict(step["node"].config), indent=2, ensure_ascii=False)}
        for step in _steps(access, definition)
    ]
    context = {
        "access": access,
        "workflow": info,
        "tab": "versions",
        "version": version,
        "definition": definition,
        "steps": steps,
        "graph": graph_view.build(definition, vertical=True),
        "graph_title": f"Diagrama de «{info.name}», versión {version.number}",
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
    return redirect(_url("editor", access, workflow_id=workflow_id))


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
        "Pausamos el flujo: no empieza solo hasta que lo reanudes."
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
