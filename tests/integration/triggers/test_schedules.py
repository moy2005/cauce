"""Horarios, despertar y avisos al buzón (PRODUCT.md, historia 14)."""

import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from cauce.engine import api as engine
from cauce.engine.infrastructure.models import Run
from cauce.triggers.application import schedules
from cauce.triggers.application.edge import EdgeSync, snapshot
from cauce.triggers.application.schedules import fire_due
from cauce.triggers.domain import edge
from cauce.triggers.domain.edge import Snapshot
from cauce.triggers.infrastructure.edge import HttpEdgeClient
from cauce.triggers.infrastructure.models import CronTrigger, InboundEvent, Trigger
from cauce.triggers.interface import deps
from cauce.workflows.application.workflows import set_paused
from cauce.workflows.interface import deps as workflow_deps
from tests.integration.triggers.conftest import EDGE_SECRET, Setup

pytestmark = pytest.mark.django_db

CREATED = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
MONDAY = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)  # lunes 9:00 en Ciudad de México


def test_fires_on_time_and_only_once(setup: Setup) -> None:
    info = setup.cron(now=CREATED)
    assert info.cron
    assert info.cron.next_fire_at == MONDAY
    assert fire_due(MONDAY - timedelta(seconds=1), store=deps.store) == 0
    assert fire_due(MONDAY + timedelta(seconds=20), store=deps.store) == 1
    assert fire_due(MONDAY + timedelta(seconds=40), store=deps.store) == 0
    [run] = setup.runs()
    assert run.trigger_id == info.id
    assert run.input == {
        "scheduled_for": "2026-12-21T15:00:00+00:00",
        "timezone": "America/Mexico_City",
    }
    row = CronTrigger.objects.get()
    assert (row.last_fired_at, row.next_fire_at) == (MONDAY, MONDAY + timedelta(days=7))


def test_after_sleeping_only_the_last_missed_turn_runs(setup: Setup) -> None:
    setup.cron(now=CREATED)
    woke = MONDAY + timedelta(days=22)
    assert fire_due(woke, store=deps.store) == 1
    [run] = setup.runs()
    assert run.input["scheduled_for"] == (MONDAY + timedelta(days=21)).isoformat()
    assert CronTrigger.objects.get().next_fire_at == MONDAY + timedelta(days=28)


@pytest.mark.parametrize(("overlap", "expected"), [("skip", 1), ("queue", 2)])
def test_overlap_policy(setup: Setup, overlap: str, expected: int) -> None:
    setup.cron("0 * * * *", overlap, now=CREATED)
    first = CREATED + timedelta(hours=1)
    fire_due(first, store=deps.store)
    fire_due(first + timedelta(hours=1), store=deps.store)
    assert len(setup.runs()) == expected
    row = CronTrigger.objects.get()
    assert row.next_fire_at == first + timedelta(hours=2)
    assert (row.last_skipped_at is not None) == (overlap == "skip")
    Run.objects.update(status="succeeded")
    assert fire_due(first + timedelta(hours=2), store=deps.store) == 1


def test_paused_workflow_skips_turns_and_resumes_without_catching_up(setup: Setup) -> None:
    setup.cron("0 * * * *", now=CREATED)

    def pause(paused: bool) -> str:
        return set_paused(
            setup.access,
            setup.workflow_id,
            paused,
            ip="",
            now=CREATED,
            store=workflow_deps.store,
        ).status

    assert pause(True) == "paused"
    assert deps.store.next_fire_at() is None  # no despierta por un flujo en pausa
    assert fire_due(CREATED + timedelta(hours=5), store=deps.store) == 0
    assert pause(False) == "active"
    assert fire_due(CREATED + timedelta(hours=5, minutes=1), store=deps.store) == 0
    assert fire_due(CREATED + timedelta(hours=6), store=deps.store) == 1


def test_a_broken_schedule_does_not_block_the_rest(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken, healthy = setup.cron(now=CREATED), setup.cron(now=CREATED)
    real = engine.start_run

    def start(version: Any, data: Any, **kwargs: Any) -> Any:
        if kwargs["trigger_id"] == broken.id:
            raise RuntimeError("falla")
        return real(version, data, **kwargs)

    monkeypatch.setattr(schedules, "start_run", start)
    assert fire_due(MONDAY, store=deps.store) == 1
    assert [run.trigger_id for run in setup.runs()] == [healthy.id]
    assert not CronTrigger.objects.filter(next_fire_at__lte=MONDAY).exists()


@pytest.mark.django_db(transaction=True)
def test_several_processes_fire_each_schedule_once(setup: Setup) -> None:
    for _ in range(6):
        setup.cron("0 * * * *", now=CREATED)
    barrier, fired = threading.Barrier(4), []

    def work() -> None:
        try:
            barrier.wait()
            fired.append(fire_due(CREATED + timedelta(hours=1), store=deps.store))
        finally:
            connection.close()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(fired) == 6
    assert Run.objects.count() == 6


# Despertar


class FakeEdge:
    def __init__(self) -> None:
        self.pushed: list[Snapshot] = []
        self.fail = False

    def push(self, snapshot: Snapshot, at: datetime) -> None:
        if self.fail:
            raise httpx.ConnectError("sin red")
        self.pushed.append(snapshot)


def test_snapshot_says_when_to_wake_and_which_hooks_are_valid(setup: Setup) -> None:
    assert snapshot(deps.store) == Snapshot(None, ())  # nada pendiente: puede dormir
    info, _ = setup.webhook()
    assert info.webhook
    setup.cron(now=CREATED)
    assert snapshot(deps.store) == Snapshot(MONDAY, (info.webhook.public_id,))
    Trigger.objects.update(enabled=False)
    CronTrigger.objects.update(next_fire_at=None)
    assert snapshot(deps.store) == Snapshot(None, ())


def test_pending_work_keeps_the_service_awake(setup: Setup) -> None:
    setup.cron(now=CREATED)
    before = timezone.now().replace(second=0, microsecond=0)
    fire_due(timezone.now(), store=deps.store)
    wake = snapshot(deps.store).next_wake_at
    assert wake is not None
    assert wake <= timezone.now()
    assert wake >= before


def test_edge_sync_only_speaks_when_something_changed(setup: Setup) -> None:
    client, now = FakeEdge(), timezone.now()
    sync = EdgeSync(client, deps.store)
    assert sync.sync(now)
    assert not sync.sync(now + timedelta(minutes=1))
    setup.webhook()
    client.fail = True
    assert not sync.sync(now + timedelta(minutes=2))
    client.fail = False
    assert sync.sync(now + timedelta(minutes=3))  # lo repite sin que cambie nada más
    assert not sync.sync(now + timedelta(minutes=4))
    assert sync.sync(now + timedelta(minutes=14))  # y cada 10 minutos, por si acaso
    assert len(client.pushed) == 3
    assert not EdgeSync(None, deps.store).sync(now)


def test_http_client_signs_what_it_sends() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200 if len(seen) == 1 else 500)

    client = HttpEdgeClient("https://edge.test/", EDGE_SECRET, httpx.MockTransport(handle))
    now = timezone.now()
    client.push(Snapshot(None, ("a",)), now)
    request = seen[0]
    assert (request.method, str(request.url)) == ("PUT", "https://edge.test/state")
    assert edge.is_authentic(
        EDGE_SECRET,
        "state",
        request.headers["x-cauce-edge-timestamp"],
        request.headers["x-cauce-edge-signature"],
        now=now,
        body=request.content,
    )
    with pytest.raises(httpx.HTTPStatusError):
        client.push(Snapshot(None, ()), now)


def _wake(secret: str) -> Any:
    ts = int(timezone.now().timestamp())
    signature = edge.sign(secret, "wake", ts)
    return Client().post(
        "/edge/wake",
        headers={"x-cauce-edge-timestamp": str(ts), "x-cauce-edge-signature": signature},
    )


def test_wake_catches_up_and_answers_the_next_hour(setup: Setup, settings: Any) -> None:
    settings.EDGE_SECRET = EDGE_SECRET
    setup.cron("0 0 1 1 *", now=timezone.now() - timedelta(days=800))
    response = _wake(EDGE_SECRET)
    assert response.status_code == 200
    assert response.headers["x-cauce"] == "1"
    data = response.json()
    assert data["hooks"] == []
    assert data["next_wake_at"] <= timezone.now().timestamp()  # hay pasos por correr
    assert len(setup.runs()) == 1
    Run.objects.all().delete()
    upcoming = CronTrigger.objects.get().next_fire_at
    assert upcoming
    assert _wake(EDGE_SECRET).json()["next_wake_at"] == upcoming.timestamp()


@pytest.mark.parametrize("configured", ["", EDGE_SECRET])
def test_only_the_edge_can_wake(setup: Setup, settings: Any, configured: str) -> None:
    settings.EDGE_SECRET = configured
    setup.cron(now=CREATED - timedelta(days=30))
    assert Client().post("/edge/wake").status_code == 403
    assert _wake("otro" * 10).status_code == 403
    assert _wake("").status_code == 403
    assert setup.runs() == []


def test_the_minute_tick_fires_syncs_and_purges(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeEdge()
    monkeypatch.setattr(deps, "edge", lambda: EdgeSync(client, deps.store))
    info, secret = setup.webhook()
    setup.send(info, secret)
    InboundEvent.objects.update(received_at=timezone.now() - timedelta(days=31))
    setup.cron(now=timezone.now() - timedelta(days=30))
    engine.reconcile()
    assert len(setup.runs()) == 2
    assert not InboundEvent.objects.exists()
    assert info.webhook
    assert client.pushed[0].hooks == (info.webhook.public_id,)
    assert json.loads(client.pushed[0].encode(timezone.now()))["next_wake_at"]
