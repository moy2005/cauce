"""Autorización de cada ruta de espacio con cada rol (PLAN.md §8, historia 2 de PRODUCT.md).

Las rutas se descubren solas desde `urls.py`: una ruta nueva sin decorador de permisos hace
fallar `test_every_workspace_route_declares_its_action`.
"""

import copy
import itertools
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from django.db import transaction
from django.test import Client
from django.urls import URLPattern, URLResolver, reverse
from django.utils import timezone
from pytest_django.plugin import DjangoDbBlocker

from cauce.datastore.infrastructure.models import DataRow, DataTable
from cauce.datastore.interface.urls import workspace_patterns as datastore_patterns
from cauce.engine.infrastructure.models import Run
from cauce.engine.interface.urls import workspace_patterns as engine_patterns
from cauce.identity.infrastructure.models import User
from cauce.insights.interface.urls import workspace_patterns as insights_patterns
from cauce.triggers.infrastructure.models import CronTrigger, Trigger
from cauce.triggers.interface.urls import workspace_patterns as trigger_patterns
from cauce.vault.infrastructure.models import Credential
from cauce.vault.interface.urls import workspace_patterns as vault_patterns
from cauce.workflows.domain.definition import (
    Definition,
    EdgeSpec,
    NodeSpec,
    definition_hash,
    starter,
)
from cauce.workflows.infrastructure.models import Workflow
from cauce.workflows.infrastructure.store import DjangoWorkflowStore
from cauce.workflows.interface.urls import workspace_patterns as workflow_patterns
from cauce.workspaces.domain.policy import Action, Role, can
from cauce.workspaces.infrastructure.models import ApiToken, Invitation, Workspace
from cauce.workspaces.interface.access import ALLOWED_METHODS, REQUIRED_ACTION
from cauce.workspaces.interface.urls import workspace_patterns
from tests.conftest import PASSWORD, add_member

# (espacio de nombres, ruta, patrón completo): las de `workspaces` y las de cada módulo con
# pantallas de espacio, incluidas las anidadas (por ejemplo, `flujos/<uuid:workflow_id>/…`).
type Route = tuple[str, URLPattern, str]


def _flatten(
    namespace: str, patterns: Sequence[URLPattern | URLResolver], prefix: str = ""
) -> list[Route]:
    routes: list[Route] = []
    for pattern in patterns:
        full = prefix + str(pattern.pattern)
        if isinstance(pattern, URLPattern):
            routes.append((namespace, pattern, full))
        else:
            routes += _flatten(namespace, pattern.url_patterns, full)
    return routes


ROUTES: list[Route] = [
    route
    for namespace, patterns in (
        ("workspaces", workspace_patterns),
        ("vault", vault_patterns),
        ("workflows", workflow_patterns),
        ("datastore", datastore_patterns),
        ("triggers", trigger_patterns),
        ("engine", engine_patterns),
        ("insights", insights_patterns),
    )
    for route in _flatten(namespace, patterns)
]


def _route_id(item: Route) -> str:
    return f"{item[0]}:{item[1].name}"


CALLERS = ["anonymous", "outsider", *[role.value for role in Role]]


@dataclass
class World:
    workspace: Workspace
    people: dict[str, User]
    target: User
    invitation: Invitation
    token: ApiToken
    other: Workspace
    other_member: User
    other_invitation: Invitation
    other_token: ApiToken
    credential: Credential
    other_credential: Credential
    workflow_id: UUID
    other_workflow_id: UUID
    row: DataRow
    other_row: DataRow
    trigger: Trigger
    other_trigger: Trigger
    run: Run
    other_run: Run


def _invitation(workspace: Workspace, inviter: User, email: str) -> Invitation:
    now = timezone.now()
    return Invitation.objects.create(
        workspace=workspace,
        email=email,
        role=Role.VIEWER,
        token_sha256=email.ljust(64, "0")[:64],
        invited_by=inviter,
        expires_at=now + timedelta(days=7),
    )


def _token(workspace: Workspace, owner: User, name: str) -> ApiToken:
    return ApiToken.objects.create(
        workspace=workspace,
        name=name,
        prefix="abcd1234",
        token_sha256=name.ljust(64, "0")[:64],
        created_by=owner,
        expires_at=timezone.now() + timedelta(days=30),
    )


def _credential(workspace: Workspace, name: str) -> Credential:
    return Credential.objects.create(
        workspace=workspace, name=name, provider="github", ciphertext=b"x", key_id="0" * 8
    )


def _workflow(workspace: Workspace, owner: User, name: str) -> UUID:
    """Flujo publicado (v1) con inicio → aviso, más un paso suelto en el borrador."""
    store, now = DjangoWorkflowStore(), timezone.now()
    info = store.create(workspace.id, name, owner.id, now, starter())
    definition = Definition(
        nodes=(*starter().nodes, NodeSpec("aviso", "transform")),
        edges=(EdgeSpec("inicio", "aviso"),),
    )
    store.edit(workspace.id, info.id, lambda _base: definition, now)
    store.publish(workspace.id, info.id, lambda d, _h: definition_hash(d), owner.id, now)
    return info.id


def _row(workspace: Workspace, owner: User) -> DataRow:
    table = DataTable.objects.create(workspace=workspace, name="clientes", created_by=owner)
    return DataRow.objects.create(table=table, values={"correo": "ana@ejemplo.com"})


def _trigger(workflow_id: UUID, owner: User, name: str) -> Trigger:
    trigger = Trigger.objects.create(
        workflow_id=workflow_id, kind="cron", name=name, created_by=owner
    )
    CronTrigger.objects.create(
        trigger=trigger, expression="0 9 * * 1", timezone="UTC", next_fire_at=timezone.now()
    )
    return trigger


def _run(workflow_id: UUID) -> Run:
    version = Workflow.objects.get(id=workflow_id).current_version
    assert version
    now = timezone.now()
    run = Run.objects.create(version=version, deadline_at=now + timedelta(hours=1))
    run.steps.create(node_key="inicio", status="queued", queued_at=now)
    run.steps.create(node_key="aviso", remaining_deps=1)
    return run


@pytest.fixture(scope="module")
def shared_world(django_db_setup: None, django_db_blocker: DjangoDbBlocker) -> Iterator[World]:
    """Crear todo esto cuesta 130 consultas: se hace una vez, dentro de una transacción que se
    deshace al final. Cada prueba corre en un punto de guardado propio (fixture `db`)."""
    with django_db_blocker.unblock(), transaction.atomic():
        yield _build_world()
        transaction.set_rollback(True)


@pytest.fixture
def world(shared_world: World, db: None) -> World:
    """Una copia: lo que una prueba cambie en memoria no llega a la siguiente."""
    return copy.deepcopy(shared_world)


def _build_world() -> World:
    numbers = itertools.count(1)

    def make_user() -> User:
        email = f"persona{next(numbers)}@ejemplo.com"
        return User.objects.create_user(email, "Persona de prueba", PASSWORD)

    def make_workspace(owner: User) -> Workspace:
        number = next(numbers)
        space = Workspace.objects.create(name=f"Espacio {number}", slug=f"espacio-{number}")
        add_member(space, owner, Role.OWNER)
        return space

    owner = make_user()
    workspace = make_workspace(owner)
    people = {Role.OWNER.value: owner}
    for role in (Role.EDITOR, Role.OPERATOR, Role.VIEWER):
        people[role.value] = make_user()
        add_member(workspace, people[role.value], role)
    target = make_user()
    add_member(workspace, target, Role.VIEWER)

    outsider = make_user()
    other = make_workspace(outsider)
    other_member = make_user()
    add_member(other, other_member, Role.VIEWER)
    people["outsider"] = outsider
    workflow_id = _workflow(workspace, owner, "Propio")
    other_workflow_id = _workflow(other, outsider, "Ajeno")
    return World(
        workspace=workspace,
        people=people,
        target=target,
        invitation=_invitation(workspace, owner, "invitada@ejemplo.com"),
        token=_token(workspace, owner, "propio"),
        other=other,
        other_member=other_member,
        other_invitation=_invitation(other, outsider, "ajena@ejemplo.com"),
        other_token=_token(other, outsider, "ajeno"),
        credential=_credential(workspace, "propia"),
        other_credential=_credential(other, "ajena"),
        workflow_id=workflow_id,
        other_workflow_id=other_workflow_id,
        row=_row(workspace, owner),
        other_row=_row(other, outsider),
        trigger=_trigger(workflow_id, owner, "propio"),
        other_trigger=_trigger(other_workflow_id, outsider, "ajeno"),
        run=_run(workflow_id),
        other_run=_run(other_workflow_id),
    )


def _kwargs(full: str, slug: str, ids: dict[str, object]) -> dict[str, object]:
    names = re.findall(r"<\w+:(\w+)>", full)
    return {"slug": slug, **{name: ids[name] for name in names}}


def _url(item: Route, world: World, *, foreign_ids: bool = False) -> str:
    namespace, route, full = item
    shared = {"key": "aviso", "number": 1, "example": "recorrido"}
    ids: dict[str, object] = shared | (
        {
            "user_id": world.other_member.id,
            "invitation_id": world.other_invitation.id,
            "token_id": world.other_token.id,
            "credential_id": world.other_credential.id,
            "workflow_id": world.other_workflow_id,
            "table_id": world.other_row.table_id,
            "row_id": world.other_row.id,
            "trigger_id": world.other_trigger.id,
            "run_id": world.other_run.id,
        }
        if foreign_ids
        else {
            "user_id": world.target.id,
            "invitation_id": world.invitation.id,
            "token_id": world.token.id,
            "credential_id": world.credential.id,
            "workflow_id": world.workflow_id,
            "table_id": world.row.table_id,
            "row_id": world.row.id,
            "trigger_id": world.trigger.id,
            "run_id": world.run.id,
        }
    )
    return reverse(f"{namespace}:{route.name}", kwargs=_kwargs(full, world.workspace.slug, ids))


# Datos válidos para que un POST llegue hasta el caso de uso.
POST_DATA = {
    "role": Role.EDITOR.value,
    "source": "inicio",
    "target": "aviso",
    "kind": "success",
    "name": "pedidos",
    "values": '{"total": 10}',
    "expression": "0 9 * * 1",
    "timezone": "UTC",
    "overlap": "skip",
}


def _call(client: Client, item: Route, url: str) -> int:
    """GET si la vista lo acepta; si no, POST (acciones que cambian algo)."""
    route = item[1]
    if "GET" in getattr(route.callback, ALLOWED_METHODS):
        return client.get(url).status_code
    return client.post(url, POST_DATA).status_code


def test_every_workspace_route_declares_its_action() -> None:
    missing = [_route_id(item) for item in ROUTES if not hasattr(item[1].callback, REQUIRED_ACTION)]
    assert missing == []
    assert len(ROUTES) >= 30


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("route", ROUTES, ids=_route_id)
def test_route_by_caller(world: World, client: Client, route: Route, caller: str) -> None:
    action: Action = getattr(route[1].callback, REQUIRED_ACTION)
    if caller != "anonymous":
        client.force_login(world.people[caller])
    status = _call(client, route, _url(route, world))

    if caller == "anonymous":
        assert status == 302  # al inicio de sesión
    elif caller == "outsider":
        # 404, no 403: a quien no es miembro no se le confirma que el espacio existe.
        assert status == 404
    elif not can(Role(caller), action):
        assert status == 403
    else:
        assert status in {200, 302}


@pytest.mark.parametrize(
    "route",
    [item for item in ROUTES if re.search(r"<uuid:", item[2])],
    ids=_route_id,
)
def test_ids_from_another_workspace_are_not_found(
    world: World, client: Client, route: Route
) -> None:
    """IDOR: el propietario de A pone en la URL de A el id de algo que es de B."""
    client.force_login(world.people[Role.OWNER.value])
    assert _call(client, route, _url(route, world, foreign_ids=True)) == 404
    world.other_invitation.refresh_from_db()
    world.other_token.refresh_from_db()
    assert world.other_invitation.revoked_at is None
    assert world.other_token.revoked_at is None
    assert world.other.memberships.filter(user=world.other_member, role=Role.VIEWER).exists()
    world.other_credential.refresh_from_db()
    assert world.other_credential.name == "ajena"
    other_workflow = Workflow.objects.get(id=world.other_workflow_id)
    assert other_workflow.name == "Ajeno"
    assert other_workflow.status == "active"
    assert other_workflow.versions.count() == 1
    assert DataRow.objects.filter(id=world.other_row.id).exists()
    assert DataTable.objects.filter(workspace=world.other).count() == 1
    world.other_trigger.refresh_from_db()
    assert (world.other_trigger.name, world.other_trigger.enabled) == ("ajeno", True)
    world.other_run.refresh_from_db()
    assert world.other_run.status == "queued"


def test_unknown_workspace_is_not_found(client: Client, world: World) -> None:
    client.force_login(world.people[Role.OWNER.value])
    assert client.get("/e/no-existe/").status_code == 404


def test_inactive_member_loses_access(client: Client, world: World) -> None:
    editor = world.people[Role.EDITOR.value]
    client.force_login(editor)
    editor.is_active = False
    editor.save(update_fields=["is_active"])
    response = client.get(reverse("workspaces:overview", kwargs={"slug": world.workspace.slug}))
    assert response.status_code in {302, 404}


def test_interface_code_never_queries_tenant_models_directly() -> None:
    """PLAN.md §7: toda consulta con inquilino pasa por el caso de uso y `for_workspace()`."""
    root = Path(__file__).resolve().parents[3] / "src" / "cauce"
    pattern = re.compile(
        r"\b(Membership|Invitation|ApiToken|ApiTokenScope|Credential|Workflow|WorkflowVersion"
        r"|Node|Edge|Trigger|WebhookTrigger|CronTrigger|InboundEvent|Run|RunDaily|StepRun|StepAttempt)\.objects\b"
    )
    offenders = [
        str(path.relative_to(root))
        for path in root.glob("*/interface/*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
