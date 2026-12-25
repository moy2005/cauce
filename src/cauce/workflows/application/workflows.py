"""Casos de uso de flujos: crear, editar el borrador, publicar versiones e historial.

Cada cambio de un paso o conexión pasa por `store.edit`, que bloquea el flujo, aplica el
cambio puro del dominio, lo valida como borrador y lo guarda: una transacción por cambio.
Un ciclo se rechaza en el momento, con los nodos que lo forman.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from cauce.audit.api import record_event
from cauce.graphs.api import Problem
from cauce.plugins.api import PLUGINS, TRIGGER
from cauce.shared.api import NotFoundError
from cauce.workflows.application.ports import CredentialLookup, EnsureTable, WorkflowStore
from cauce.workflows.domain.definition import (
    Definition,
    EdgeSpec,
    NodeSpec,
    definition_hash,
    draft_problems,
    publish_problems,
    put_edge,
    put_node,
    remove_edge,
    remove_node,
    starter,
)
from cauce.workflows.domain.errors import (
    InvalidGraphError,
    InvalidWorkflowNameError,
    NothingToPublishError,
    TooManyWorkflowsError,
    WorkflowNameTakenError,
)
from cauce.workflows.domain.examples import EXAMPLES
from cauce.workflows.domain.workflows import (
    MAX_NAME_LENGTH,
    MAX_WORKFLOWS,
    Actions,
    VersionInfo,
    WorkflowInfo,
)
from cauce.workspaces.api import Access, Action, authorize


def _name(value: str) -> str:
    name = " ".join(value.split())
    if not name or len(name) > MAX_NAME_LENGTH:
        raise InvalidWorkflowNameError
    return name


def _record(action: str, access: Access, workflow: WorkflowInfo, ip: str, **extra: object) -> None:
    record_event(
        action,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="workflow",
        target_id=str(workflow.id),
        metadata={"name": workflow.name, **extra},
        ip=ip or None,
    )


def _credential_problems(
    access: Access, definition: Definition, credentials: CredentialLookup
) -> list[Problem]:
    """Cada credencial debe ser de este espacio y del proveedor que el paso acepta."""
    wanted = {n.credential_id for n in definition.nodes if n.credential_id}
    found = credentials.providers(access.workspace.id, wanted) if wanted else {}
    problems = []
    for node in definition.nodes:
        if node.credential_id is None:
            continue
        plugin = PLUGINS.get(node.plugin)
        provider = found.get(node.credential_id)
        if provider is None:
            problems.append(
                Problem(
                    "unknown_credential",
                    f"«{node.key}» usa una cuenta conectada que ya no existe.",
                    (node.key,),
                )
            )
        elif plugin and provider not in plugin.credential_providers:
            problems.append(
                Problem(
                    "wrong_credential", f"«{node.key}» no acepta esa cuenta conectada.", (node.key,)
                )
            )
    return problems


def _checked(
    access: Access, credentials: CredentialLookup, change: Callable[[Definition], Definition]
) -> Callable[[Definition], Definition]:
    def apply(base: Definition) -> Definition:
        updated = change(base)
        problems = draft_problems(updated, PLUGINS) + _credential_problems(
            access, updated, credentials
        )
        if problems:
            raise InvalidGraphError(problems)
        return updated

    return apply


def list_workflows(access: Access, *, store: WorkflowStore) -> list[WorkflowInfo]:
    authorize(access, Action.WORKFLOWS_VIEW)
    return store.list(access.workspace.id)


def get_workflow(access: Access, workflow_id: UUID, *, store: WorkflowStore) -> WorkflowInfo:
    authorize(access, Action.WORKFLOWS_VIEW)
    found = store.get(access.workspace.id, workflow_id)
    if found is None:
        raise NotFoundError
    return found


def working_definition(access: Access, workflow_id: UUID, *, store: WorkflowStore) -> Definition:
    get_workflow(access, workflow_id, store=store)
    found = store.working_definition(access.workspace.id, workflow_id)
    if found is None:
        raise NotFoundError
    return found


def check_for_publish(
    definition: Definition, *, access: Access, credentials: CredentialLookup
) -> list[Problem]:
    """Lo que hoy impediría publicar. Se muestra en el editor sin intentar publicar."""
    return publish_problems(definition, PLUGINS) + _credential_problems(
        access, definition, credentials
    )


def _room(access: Access, store: WorkflowStore) -> None:
    if store.count(access.workspace.id) >= MAX_WORKFLOWS:
        raise TooManyWorkflowsError


def create_workflow(
    access: Access, name: str, *, ip: str, now: datetime, store: WorkflowStore
) -> WorkflowInfo:
    authorize(access, Action.WORKFLOWS_EDIT)
    clean = _name(name)
    _room(access, store)
    if store.name_taken(access.workspace.id, clean):
        raise WorkflowNameTakenError
    info = store.create(access.workspace.id, clean, access.user_id, now, starter())
    _record(Actions.CREATED, access, info, ip)
    return info


def load_example(
    access: Access,
    key: str,
    *,
    ip: str,
    now: datetime,
    store: WorkflowStore,
    ensure_table: EnsureTable,
) -> WorkflowInfo:
    """Copia un ejemplo como borrador nuevo, con las tablas que necesita."""
    authorize(access, Action.WORKFLOWS_EDIT)
    example = EXAMPLES.get(key)
    if example is None:
        raise NotFoundError
    _room(access, store)
    name, number = example.name, 1
    while store.name_taken(access.workspace.id, name):
        number += 1
        name = f"{example.name} {number}"
    for table in example.tables:
        ensure_table(access, table, ip=ip)
    info = store.create(access.workspace.id, name, access.user_id, now, example.definition)
    _record(Actions.CREATED, access, info, ip, example=key)
    return info


def edit_definition(
    access: Access,
    workflow_id: UUID,
    change: Callable[[Definition], Definition],
    *,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    authorize(access, Action.WORKFLOWS_EDIT)
    updated = store.edit(
        access.workspace.id, workflow_id, _checked(access, credentials, change), now
    )
    if updated is None:
        raise NotFoundError
    return updated


def save_node(
    access: Access,
    workflow_id: UUID,
    node: NodeSpec,
    *,
    replacing: str | None = None,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    def change(base: Definition) -> Definition:
        if replacing is not None and base.node(replacing) is None:
            raise NotFoundError
        return put_node(base, node, replacing=replacing)

    return edit_definition(
        access, workflow_id, change, now=now, store=store, credentials=credentials
    )


def delete_node(
    access: Access,
    workflow_id: UUID,
    key: str,
    *,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    def change(base: Definition) -> Definition:
        node = base.node(key)
        if node is None:
            raise NotFoundError
        if node.plugin == TRIGGER:
            raise InvalidGraphError(
                [
                    Problem(
                        "root_required",
                        "El inicio no se puede borrar: todo flujo lo necesita.",
                        (key,),
                    )
                ]
            )
        return remove_node(base, key)

    return edit_definition(
        access, workflow_id, change, now=now, store=store, credentials=credentials
    )


def save_edge(
    access: Access,
    workflow_id: UUID,
    edge: EdgeSpec,
    *,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    return edit_definition(
        access,
        workflow_id,
        lambda base: put_edge(base, edge),
        now=now,
        store=store,
        credentials=credentials,
    )


def delete_edge(
    access: Access,
    workflow_id: UUID,
    identity: tuple[str, str, str],
    *,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    def change(base: Definition) -> Definition:
        if not any(e.identity == identity for e in base.edges):
            raise NotFoundError
        return remove_edge(base, identity)

    return edit_definition(
        access, workflow_id, change, now=now, store=store, credentials=credentials
    )


def replace_definition(
    access: Access,
    workflow_id: UUID,
    definition: Definition,
    *,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> Definition:
    """Para la API: el borrador completo de una vez."""
    return edit_definition(
        access, workflow_id, lambda _base: definition, now=now, store=store, credentials=credentials
    )


def publish(
    access: Access,
    workflow_id: UUID,
    *,
    ip: str,
    now: datetime,
    store: WorkflowStore,
    credentials: CredentialLookup,
) -> VersionInfo:
    """Congela el borrador como la versión siguiente. Las ejecuciones en curso no cambian."""
    authorize(access, Action.WORKFLOWS_EDIT)
    workflow = get_workflow(access, workflow_id, store=store)

    def check(draft: Definition, current_hash: str | None) -> str:
        if not draft.nodes:
            raise NothingToPublishError
        problems = check_for_publish(draft, access=access, credentials=credentials)
        if problems:
            raise InvalidGraphError(problems)
        digest = definition_hash(draft)
        if digest == current_hash:
            raise NothingToPublishError
        return digest

    version = store.publish(access.workspace.id, workflow_id, check, access.user_id, now)
    if version is None:
        raise NotFoundError
    _record(Actions.PUBLISHED, access, workflow, ip, version=version.number)
    return version


def discard_draft(access: Access, workflow_id: UUID, *, ip: str, store: WorkflowStore) -> None:
    authorize(access, Action.WORKFLOWS_EDIT)
    workflow = get_workflow(access, workflow_id, store=store)
    if not store.discard_draft(access.workspace.id, workflow_id):
        raise NothingToPublishError(
            "No hay borrador que descartar, o el flujo aún no tiene versión."
        )
    _record(Actions.DRAFT_DISCARDED, access, workflow, ip)


def list_versions(access: Access, workflow_id: UUID, *, store: WorkflowStore) -> list[VersionInfo]:
    get_workflow(access, workflow_id, store=store)
    return store.versions(access.workspace.id, workflow_id)


def get_version(
    access: Access, workflow_id: UUID, number: int, *, store: WorkflowStore
) -> tuple[VersionInfo, Definition]:
    get_workflow(access, workflow_id, store=store)
    found = store.version(access.workspace.id, workflow_id, number)
    if found is None:
        raise NotFoundError
    return found


def rename_workflow(
    access: Access, workflow_id: UUID, name: str, *, ip: str, now: datetime, store: WorkflowStore
) -> WorkflowInfo:
    authorize(access, Action.WORKFLOWS_EDIT)
    before = get_workflow(access, workflow_id, store=store)
    clean = _name(name)
    if store.name_taken(access.workspace.id, clean, exclude=workflow_id):
        raise WorkflowNameTakenError
    store.rename(access.workspace.id, workflow_id, clean, now)
    after = get_workflow(access, workflow_id, store=store)
    if clean != before.name:
        _record(Actions.RENAMED, access, after, ip, before=before.name)
    return after


def set_archived(
    access: Access,
    workflow_id: UUID,
    archived: bool,
    *,
    ip: str,
    now: datetime,
    store: WorkflowStore,
) -> WorkflowInfo:
    authorize(access, Action.WORKFLOWS_EDIT)
    workflow = get_workflow(access, workflow_id, store=store)
    if archived == (workflow.status == "archived"):
        return workflow
    status = "archived" if archived else ("active" if workflow.current_version else "draft")
    store.set_status(access.workspace.id, workflow_id, status, now)
    _record(Actions.ARCHIVED if archived else Actions.RESTORED, access, workflow, ip)
    return get_workflow(access, workflow_id, store=store)


def set_paused(
    access: Access,
    workflow_id: UUID,
    paused: bool,
    *,
    ip: str,
    now: datetime,
    store: WorkflowStore,
) -> WorkflowInfo:
    """En pausa, los disparadores no arrancan ejecuciones; a mano sí se puede ejecutar."""
    authorize(access, Action.WORKFLOWS_PAUSE)
    workflow = get_workflow(access, workflow_id, store=store)
    if workflow.status != ("active" if paused else "paused"):
        return workflow
    store.set_status(access.workspace.id, workflow_id, "paused" if paused else "active", now)
    _record(Actions.PAUSED if paused else Actions.RESUMED, access, workflow, ip)
    return get_workflow(access, workflow_id, store=store)


def delete_workflow(access: Access, workflow_id: UUID, *, ip: str, store: WorkflowStore) -> None:
    authorize(access, Action.WORKFLOWS_EDIT)
    workflow = get_workflow(access, workflow_id, store=store)
    store.delete(access.workspace.id, workflow_id)
    _record(Actions.DELETED, access, workflow, ip)
