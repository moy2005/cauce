"""Tokens de API: se muestran una vez, se limitan por alcance y por el rol de quien los creó."""

import re
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from cauce.identity.infrastructure.models import User
from cauce.workspaces.domain.policy import Role
from cauce.workspaces.infrastructure.models import ApiToken, Membership, Workspace
from tests.conftest import MakeUser, MakeWorkspace, add_member

pytestmark = pytest.mark.django_db


def _create_token(client: Client, workspace: Workspace, scopes: list[str]) -> str:
    response = client.post(
        f"/e/{workspace.slug}/tokens/", {"name": "ERP", "scopes": scopes, "days": "30"}
    )
    assert response.status_code == 302
    page = client.get(f"/e/{workspace.slug}/tokens/").content.decode()
    match = re.search(r"cau_[a-z0-9]{8}_[\w-]{43}", page)
    assert match, "el token completo se muestra una vez"
    assert match.group(0) not in client.get(f"/e/{workspace.slug}/tokens/").content.decode()
    return match.group(0)


def _api(token: str, path: str) -> tuple[int, dict[str, object] | list[object], str]:
    response = Client().get(f"/api/v1/{path}", HTTP_AUTHORIZATION=f"Bearer {token}")
    return response.status_code, response.json(), response["Content-Type"]


@pytest.fixture
def owner_client(make_user: MakeUser) -> tuple[Client, User]:
    owner = make_user()
    client = Client()
    client.force_login(owner)
    return client, owner


def test_token_reads_only_its_own_workspace(
    owner_client: tuple[Client, User], make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    workspace = make_workspace(owner, "Mío")
    other = make_workspace(make_user(), "Ajeno")
    stranger = make_user("ajena@ejemplo.com")
    add_member(other, stranger, Role.VIEWER)
    token = _create_token(client, workspace, ["members.view"])

    status, body, _ = _api(token, "token/")
    assert status == 200
    assert isinstance(body, dict)
    assert body["workspace"] == {"id": str(workspace.id), "name": "Mío", "slug": workspace.slug}
    assert body["scopes"] == ["members.view"]

    status, members, _ = _api(token, "members/")
    assert status == 200
    assert [m["email"] for m in members] == [owner.email]  # type: ignore[index]
    stored = ApiToken.objects.get()
    assert stored.last_used_at is not None
    assert token not in stored.token_sha256


def test_missing_scope_is_forbidden(
    owner_client: tuple[Client, User], make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    token = _create_token(client, make_workspace(owner), ["members.view"])
    status, body, content_type = _api(token, "audit-events/")
    assert status == 403
    assert content_type == "application/problem+json"
    assert isinstance(body, dict)
    assert body["code"] == "permission_denied"


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer cau_falso", "Token cau_x", "Basic abc"])
def test_without_a_valid_token_answers_401(header: str) -> None:
    response = Client().get("/api/v1/token/", HTTP_AUTHORIZATION=header)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"


def test_revoked_and_expired_tokens_stop_working(
    owner_client: tuple[Client, User], make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    workspace = make_workspace(owner)
    revoked = _create_token(client, workspace, ["members.view"])
    client.post(f"/e/{workspace.slug}/tokens/{ApiToken.objects.get().id}/revocar/")
    assert _api(revoked, "token/")[0] == 401

    expired = _create_token(client, workspace, ["members.view"])
    ApiToken.objects.filter(revoked_at__isnull=True).update(
        created_at=timezone.now() - timedelta(days=31),
        expires_at=timezone.now() - timedelta(days=1),
    )
    assert _api(expired, "token/")[0] == 401


def test_token_never_exceeds_the_creator_current_role(
    owner_client: tuple[Client, User], make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    workspace = make_workspace(owner)
    add_member(workspace, make_user(), Role.OWNER)
    token = _create_token(client, workspace, ["audit.view", "members.view"])
    assert _api(token, "audit-events/")[0] == 200

    Membership.objects.filter(workspace=workspace, user=owner).update(role=Role.EDITOR)
    assert _api(token, "audit-events/")[0] == 403  # un editor no ve la bitácora
    assert _api(token, "members/")[0] == 200

    Membership.objects.filter(workspace=workspace, user=owner).delete()
    assert _api(token, "members/")[0] == 401


def test_scopes_outside_the_list_are_rejected(
    owner_client: tuple[Client, User], make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    workspace = make_workspace(owner)
    for scopes in ([], ["workspace.delete"], ["members.manage"]):
        response = client.post(
            f"/e/{workspace.slug}/tokens/", {"name": "x", "scopes": scopes, "days": "30"}
        )
        assert response.status_code == 422
    response = client.post(
        f"/e/{workspace.slug}/tokens/", {"name": "x", "scopes": ["runs.view"], "days": "9999"}
    )
    assert response.status_code == 422
    assert not ApiToken.objects.exists()


def test_audit_api_paginates_and_validates(
    owner_client: tuple[Client, User], make_workspace: MakeWorkspace
) -> None:
    client, owner = owner_client
    workspace = make_workspace(owner)
    token = _create_token(client, workspace, ["audit.view"])
    status, events, _ = _api(token, "audit-events/")
    assert status == 200
    assert isinstance(events, list)
    assert events[0]["action"] == "api_token.created"  # type: ignore[index]
    assert _api(token, "audit-events/?before=no-es-un-id")[0] == 400
