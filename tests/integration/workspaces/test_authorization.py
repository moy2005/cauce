"""Autorización de cada ruta de espacio con cada rol (PLAN.md §8, historia 2 de PRODUCT.md).

Las rutas se descubren solas desde `urls.py`: una ruta nueva sin decorador de permisos hace
fallar `test_every_workspace_route_declares_its_action`.
"""

import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from django.test import Client
from django.urls import URLPattern, reverse
from django.utils import timezone

from cauce.identity.infrastructure.models import User
from cauce.vault.infrastructure.models import Credential
from cauce.vault.interface.urls import workspace_patterns as vault_patterns
from cauce.workspaces.domain.policy import Action, Role, can
from cauce.workspaces.infrastructure.models import ApiToken, Invitation, Workspace
from cauce.workspaces.interface.access import ALLOWED_METHODS, REQUIRED_ACTION
from cauce.workspaces.interface.urls import workspace_patterns
from tests.conftest import MakeUser, MakeWorkspace, add_member

# (espacio de nombres, ruta): las de `workspaces` y las de cada módulo con pantallas de espacio.
ROUTES: list[tuple[str, URLPattern]] = [
    (namespace, pattern)
    for namespace, patterns in (("workspaces", workspace_patterns), ("vault", vault_patterns))
    for pattern in patterns
    if isinstance(pattern, URLPattern)
]


def _route_id(item: tuple[str, URLPattern]) -> str:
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


@pytest.fixture
def world(make_user: MakeUser, make_workspace: MakeWorkspace) -> World:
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
    )


def _kwargs(route: URLPattern, slug: str, ids: dict[str, UUID]) -> dict[str, object]:
    names = re.findall(r"<\w+:(\w+)>", str(route.pattern))
    return {"slug": slug, **{name: ids[name] for name in names}}


def _url(item: tuple[str, URLPattern], world: World, *, foreign_ids: bool = False) -> str:
    namespace, route = item
    ids = (
        {
            "user_id": world.other_member.id,
            "invitation_id": world.other_invitation.id,
            "token_id": world.other_token.id,
            "credential_id": world.other_credential.id,
        }
        if foreign_ids
        else {
            "user_id": world.target.id,
            "invitation_id": world.invitation.id,
            "token_id": world.token.id,
            "credential_id": world.credential.id,
        }
    )
    return reverse(f"{namespace}:{route.name}", kwargs=_kwargs(route, world.workspace.slug, ids))


# Datos válidos para que un POST llegue hasta el caso de uso.
POST_DATA = {"role": Role.EDITOR.value}


def _call(client: Client, item: tuple[str, URLPattern], url: str) -> int:
    """GET si la vista lo acepta; si no, POST (acciones que cambian algo)."""
    route = item[1]
    if "GET" in getattr(route.callback, ALLOWED_METHODS):
        return client.get(url).status_code
    return client.post(url, POST_DATA).status_code


def test_every_workspace_route_declares_its_action() -> None:
    missing = [_route_id(item) for item in ROUTES if not hasattr(item[1].callback, REQUIRED_ACTION)]
    assert missing == []
    assert len(ROUTES) >= 17


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("route", ROUTES, ids=_route_id)
def test_route_by_caller(
    client: Client, world: World, route: tuple[str, URLPattern], caller: str
) -> None:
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
    [item for item in ROUTES if re.search(r"<uuid:", str(item[1].pattern))],
    ids=_route_id,
)
def test_ids_from_another_workspace_are_not_found(
    client: Client, world: World, route: tuple[str, URLPattern]
) -> None:
    """IDOR: el propietario de A pone en la URL de A el id de algo que es de B."""
    client.force_login(world.people[Role.OWNER.value])
    assert client.post(_url(route, world, foreign_ids=True), POST_DATA).status_code == 404
    world.other_invitation.refresh_from_db()
    world.other_token.refresh_from_db()
    assert world.other_invitation.revoked_at is None
    assert world.other_token.revoked_at is None
    assert world.other.memberships.filter(user=world.other_member, role=Role.VIEWER).exists()
    world.other_credential.refresh_from_db()
    assert world.other_credential.name == "ajena"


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
    pattern = re.compile(r"\b(Membership|Invitation|ApiToken|ApiTokenScope|Credential)\.objects\b")
    offenders = [
        str(path.relative_to(root))
        for path in root.glob("*/interface/*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
