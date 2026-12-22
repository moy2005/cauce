"""Topes: cuota diaria, plazo de cada espacio, peticiones por token y cantidad de cosas."""

from datetime import timedelta

import pytest
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, override_settings
from django.utils import timezone

from cauce.audit.infrastructure.models import AuditEvent
from cauce.engine.domain.runs import QuotaExceededError
from cauce.engine.infrastructure.models import Run, RunDaily
from cauce.identity.api import purge_sessions
from cauce.workflows.application import workflows as workflow_cases
from cauce.workspaces.application import tokens, workspaces
from cauce.workspaces.domain import policy
from cauce.workspaces.domain.workspaces import Access, WorkspaceInfo
from cauce.workspaces.infrastructure.models import Workspace
from cauce.workspaces.interface import deps
from tests.conftest import MakeUser, MakeWorkspace
from tests.integration.engine.conftest import Harness, node


def test_daily_quota_counts_the_last_24_hours(harness: Harness) -> None:
    version = harness.publish(node("a"))
    harness.engine.runs_per_day = 2
    first = harness.start(version, idempotency_key="uno")
    harness.start(version)
    with pytest.raises(QuotaExceededError):
        harness.start(version)
    assert Run.objects.count() == 2  # la que se pasó no deja rastro
    # Un webhook repetido no es una ejecución nueva: se reconoce aunque no quede cuota.
    assert harness.start(version, idempotency_key="uno") == first
    harness.clock.advance(24 * 3600 + 1)
    harness.start(version)


def test_quota_is_per_workspace(
    harness: Harness, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    harness.engine.runs_per_day = 1
    harness.start(harness.publish(node("a")))
    harness.workspace = make_workspace(make_user())
    harness.start(harness.publish(node("a")))


def test_each_workspace_keeps_its_own_history(
    harness: Harness, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    Workspace.objects.filter(id=harness.workspace.id).update(retention_days=7)
    short = harness.run(node("a"))
    harness.workspace = make_workspace(make_user())
    long = harness.run(node("a"))
    harness.clock.advance(8 * 24 * 3600)
    assert harness.engine.reconcile()["purged"] == 1
    assert list(Run.objects.values_list("id", flat=True)) == [long.id]
    assert RunDaily.objects.get().workflow_id == short.version.workflow_id
    harness.clock.advance(23 * 24 * 3600)
    assert harness.engine.reconcile()["purged"] == 1


def test_owner_changes_the_retention(
    client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    owner = make_user()
    workspace = make_workspace(owner, "Tienda")
    client.force_login(owner)
    url = f"/e/{workspace.slug}/ajustes/"
    assert 'value="30" selected' in client.get(url).content.decode()
    assert client.post(url, {"name": "Tienda", "retention": "7"}).status_code == 302
    workspace.refresh_from_db()
    assert workspace.retention_days == 7
    # Solo queda en la bitácora lo que cambió.
    actions = AuditEvent.objects.filter(workspace_id=workspace.id).values_list("action", flat=True)
    assert list(actions) == ["workspace.retention_changed"]
    assert "7 días" in client.get(f"/e/{workspace.slug}/ejecuciones/").content.decode()
    assert "de 30 a 7 días" in client.get(f"/e/{workspace.slug}/bitacora/").content.decode()
    assert client.post(url, {"name": "Tienda", "retention": "365"}).status_code == 422
    access = Access(WorkspaceInfo(workspace.id, "", ""), owner.id, policy.Role.OWNER)
    with pytest.raises(ValueError, match="Plazo"):
        workspaces.change_retention(access, 365, ip="", store=deps.store)


@override_settings(API_REQUESTS_PER_MINUTE=2)
def test_each_token_has_a_rate_limit(
    client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    cache.clear()
    owner = make_user()
    space = make_workspace(owner)
    access = Access(WorkspaceInfo(space.id, space.name, space.slug), owner.id, policy.Role.OWNER)

    def headers() -> dict[str, str]:
        raw, _ = tokens.create_token(
            access,
            name="prueba",
            scopes=[policy.Action.RUNS_VIEW],
            days=30,
            ip="",
            now=timezone.now(),
            store=deps.store,
        )
        return {"Authorization": f"Bearer {raw}"}

    one, other = headers(), headers()
    codes = [client.get("/api/v1/runs/", headers=one).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    blocked = client.get("/api/v1/runs/", headers=one)
    assert blocked.json()["code"] == "throttled"
    assert "Espera un momento" in blocked.json()["title"]
    assert int(blocked["Retry-After"]) > 0
    assert client.get("/api/v1/runs/", headers=other).status_code == 200


def test_people_and_workspaces_have_a_cap(
    client: Client,
    make_user: MakeUser,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = make_user()
    space = make_workspace(owner)
    client.force_login(owner)
    monkeypatch.setattr(workspaces, "MAX_OWNED", 1)
    refused = client.post("/espacios/", {"name": "Otro"})
    assert refused.status_code == 422
    assert "máximo de espacios" in refused.content.decode()
    monkeypatch.setattr(workflow_cases, "MAX_WORKFLOWS", 0)
    full = client.post(f"/e/{space.slug}/flujos/nuevo/", {"name": "Uno"})
    assert full.status_code == 422
    assert "máximo de flujos" in full.content.decode()


def test_expired_sessions_are_deleted(db: None) -> None:
    now = timezone.now()
    Session.objects.create(session_key="vieja", session_data="", expire_date=now)
    Session.objects.create(
        session_key="viva", session_data="", expire_date=now + timedelta(hours=1)
    )
    assert purge_sessions(now + timedelta(seconds=1)) == 1
    assert Session.objects.get().session_key == "viva"
