"""El panel y sus métricas, con ejecuciones de verdad."""

from datetime import timedelta
from typing import Any

import pytest
from django.test import Client

from cauce.engine.infrastructure.models import Run, RunDaily
from cauce.engine.interface import deps
from cauce.insights.application.dashboard import dashboard
from cauce.shared.api import step_name
from cauce.workspaces.api import Access, WorkspaceInfo
from cauce.workspaces.domain.policy import Role
from tests.conftest import MakeUser, MakeWorkspace, add_member
from tests.integration.engine.conftest import Harness, harness, node, reply

__all__ = ["harness"]
pytestmark = pytest.mark.django_db

BROKEN: dict[str, Any] = {"output": {"x": "{{ trigger.falta }}"}}


@pytest.fixture(autouse=True)
def _same_engine(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps, "engine", lambda: harness.engine)


def access(harness: Harness) -> Access:
    space = harness.workspace
    return Access(WorkspaceInfo(space.id, space.name, space.slug), harness.owner.id, Role.VIEWER)


def test_numbers_of_the_period(harness: Harness) -> None:
    harness.run(node("viejo"))
    harness.clock.advance(10 * 86400)
    for _ in range(3):
        harness.run(node("bien"))
    harness.run(node("mal", config=BROKEN))
    harness.engine.cancel(harness.start(harness.publish(node("nada"))))
    harness.http.responses = [reply(503), reply(200)]
    harness.run(node("llamar", "http_request", config={"method": "GET", "url": "https://a.mx"}))
    harness.start(harness.publish(node("en_curso")))

    board = dashboard(access(harness), 7, now=harness.clock())
    metrics = board.metrics
    assert (metrics.succeeded, metrics.failed, metrics.cancelled) == (4, 1, 1)
    assert metrics.success_rate == 80  # la cancelada no cuenta
    assert metrics.active_runs == 1
    assert metrics.queued_steps == 1
    assert metrics.all_time == 7
    assert len(board.chart.bars) == 7
    assert board.chart.bars[-1].count.total == 6
    assert [run.error_code for run in board.pending] == ["step_failed"]
    by_plugin = {item.plugin: item for item in metrics.plugins}
    assert "trigger" not in by_plugin
    http = by_plugin["http_request"]
    assert (http.attempts, http.retries, http.failures) == (2, 1, 0)
    assert by_plugin["transform"].failures == 1
    assert metrics.p50_ms is not None
    assert metrics.p95_ms is not None
    assert metrics.p95_ms >= metrics.p50_ms

    month = dashboard(access(harness), 30, now=harness.clock())
    assert month.metrics.succeeded == 5


def test_totals_survive_the_purge(harness: Harness) -> None:
    version = harness.publish(node("a"))
    for _ in range(2):
        harness.start(version)
    harness.drain()
    harness.run(node("mal", config=BROKEN))
    before = dashboard(access(harness), 30, now=harness.clock()).metrics.all_time
    harness.clock.advance(31 * 86400)
    harness.run(node("nuevo"))
    assert harness.engine.reconcile()["purged"] == 3
    assert harness.engine.reconcile()["purged"] == 0  # no se cuentan dos veces
    assert Run.objects.count() == 1
    assert before == 3
    assert dashboard(access(harness), 30, now=harness.clock()).metrics.all_time == 4
    assert sorted(RunDaily.objects.values_list("succeeded", "failed")) == [(0, 1), (2, 0)]

    # Otra tanda del mismo flujo y del mismo día se suma a la fila que ya existe.
    row = RunDaily.objects.get(succeeded=2)
    late = harness.start(version)
    harness.drain()
    Run.objects.filter(id=late).update(
        created_at=harness.clock() - timedelta(days=31), finished_at=harness.clock() - timedelta(31)
    )
    RunDaily.objects.filter(succeeded=2).update(day=(harness.clock() - timedelta(days=31)).date())
    assert harness.engine.reconcile()["purged"] == 1
    assert RunDaily.objects.get(workflow_id=row.workflow_id).succeeded == 3


def test_other_workspaces_do_not_count(
    harness: Harness, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    harness.run(node("a"))
    stranger = make_user()
    other = make_workspace(stranger)
    theirs = Access(WorkspaceInfo(other.id, other.name, other.slug), stranger.id, Role.OWNER)
    board = dashboard(theirs, 30, now=harness.clock())
    assert (board.metrics.finished, board.metrics.all_time, board.metrics.plugins) == (0, 0, [])
    assert (board.recent, board.pending, board.has_workflows) == ([], [], False)
    assert board.metrics.success_rate is None


def test_screen(harness: Harness) -> None:
    client = Client()
    client.force_login(harness.owner)
    url = f"/e/{harness.workspace.slug}/panel/"
    empty = client.get(url).content.decode()
    assert "Empieza con un flujo" in empty
    assert "Usar un ejemplo" in empty
    harness.publish(node("a"))
    assert "Tus flujos aún no han trabajado" in client.get(url).content.decode()
    harness.run(node("mal", config=BROKEN))
    page = client.get(url + "?dias=30").content.decode()
    assert "Necesita tu atención" in page
    assert "El paso «Mal» falló" in page
    assert "chart-bar" in page
    assert client.get(url + "?dias=abc").status_code == 200


def test_a_failure_stops_asking_for_attention_when_the_flow_runs_again(harness: Harness) -> None:
    version = harness.publish(node("a", config={"output": {"x": "{{ trigger.dato }}"}}))
    first = harness.start(version)
    second = harness.start(version)
    harness.drain()
    board = dashboard(access(harness), 7, now=harness.clock())
    assert board.metrics.failed == 2
    assert [run.id for run in board.pending] == [second]  # uno por flujo: el último
    assert first != second
    harness.start(version, {"dato": 1})
    harness.drain()
    assert dashboard(access(harness), 7, now=harness.clock()).pending == []


def test_step_name_is_readable() -> None:
    assert step_name("guardar_pedido") == "Guardar pedido"
    assert step_name("a") == "A"


def test_retry_from_home(harness: Harness, make_user: MakeUser) -> None:
    run = harness.run(node("mal", config=BROKEN))
    home = f"/e/{harness.workspace.slug}/panel/"
    retry = f"/e/{harness.workspace.slug}/ejecuciones/{run.id}/reintentar/"
    viewer = make_user()
    add_member(harness.workspace, viewer, Role.VIEWER)
    client = Client()
    client.force_login(viewer)
    page = client.get(home).content.decode()
    assert "Ver qué pasó" in page
    assert retry not in page
    client.force_login(harness.owner)
    assert f'action="{retry}"' in client.get(home).content.decode()
    client.post(retry)
    assert "Necesita tu atención" not in client.get(home).content.decode()  # ya se reintenta
