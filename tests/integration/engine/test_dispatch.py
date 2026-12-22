"""Despachadores y tareas de Celery."""

import threading
import time
from typing import Any
from uuid import UUID, uuid4

import pytest

from cauce.engine.application import ticks
from cauce.engine.infrastructure import dispatch
from cauce.engine.infrastructure.dispatch import CeleryDispatcher, EmbeddedDispatcher
from cauce.engine.interface import deps
from config.celery import app


def test_embedded_runs_now_later_and_reconciles() -> None:
    done: list[UUID] = []
    reconciled = threading.Event()
    event = threading.Event()
    first, second = uuid4(), uuid4()

    def run_step(step_id: UUID) -> None:
        done.append(step_id)
        if len(done) == 2:
            event.set()

    embedded = EmbeddedDispatcher(run_step, reconciled.set, reconcile_every_s=0.05)
    try:
        start = time.monotonic()
        embedded.dispatch_later(second, 0.2)
        embedded.dispatch([first])
        assert event.wait(5)
        assert done == [first, second]
        assert time.monotonic() - start >= 0.2
        assert reconciled.wait(5)
    finally:
        embedded.stop()


def test_embedded_survives_a_failing_step() -> None:
    event = threading.Event()
    calls: list[UUID] = []

    def run_step(step_id: UUID) -> None:
        calls.append(step_id)
        if len(calls) == 1:
            raise RuntimeError("falla")
        event.set()

    embedded = EmbeddedDispatcher(run_step, lambda: None)
    try:
        embedded.dispatch([uuid4(), uuid4()])
        assert event.wait(5)
    finally:
        embedded.stop()


def test_celery_sends_a_group_and_delayed_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, Any]] = []

    class Signature:
        def __init__(self, name: str, args: tuple[str]) -> None:
            self.name, self.args = name, args

        def apply_async(self, countdown: float = 0) -> None:
            sent.append(("later", (self.name, self.args, countdown)))

    class Group:
        def __init__(self, signatures: Any) -> None:
            self.signatures = list(signatures)

        def apply_async(self) -> None:
            sent.append(("group", [(s.name, s.args) for s in self.signatures]))

    monkeypatch.setattr(dispatch, "signature", Signature)
    monkeypatch.setattr(dispatch, "group", Group)
    a, b = uuid4(), uuid4()
    celery = CeleryDispatcher()
    celery.dispatch([a, b])
    celery.dispatch([])
    celery.dispatch_later(a, 7.5)
    assert sent == [
        ("group", [("engine.execute_step", (str(a),)), ("engine.execute_step", (str(b),))]),
        ("later", ("engine.execute_step", (str(a),), 7.5)),
    ]


def test_tasks_are_registered_and_beat_reconciles_every_minute() -> None:
    app.loader.import_default_modules()
    assert {"engine.execute_step", "engine.reconcile"} <= set(app.tasks)
    assert app.conf.beat_schedule["reconciliar"] == {"task": "engine.reconcile", "schedule": 60.0}


def test_embedded_starts_with_the_web_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tras dormir, el servicio se pone al día aunque nadie ejecute nada."""
    reconciled = threading.Event()
    embedded = EmbeddedDispatcher(lambda _step: None, reconciled.set)
    monkeypatch.setattr(deps.engine(), "dispatcher", embedded)
    try:
        deps.start_background()
        assert reconciled.wait(5)
    finally:
        embedded.stop()


def test_a_failing_hook_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeEngine:
        def reconcile(self) -> dict[str, int]:
            return {"lost": 0}

    ran: list[str] = []

    def fail() -> None:
        raise RuntimeError("sin red")

    monkeypatch.setattr(ticks, "_hooks", {})
    ticks.every_minute("falla", fail)
    ticks.every_minute("sigue", lambda: ran.append("sigue"))
    assert ticks.tick(FakeEngine()) == {"lost": 0}  # type: ignore[arg-type]
    assert ran == ["sigue"]
