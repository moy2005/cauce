"""Carreras reales entre hilos con su propia conexión: sin la transacción de la prueba."""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from typing import Any
from uuid import UUID

import pytest
from django.db import connection

from cauce.engine.infrastructure.models import Run, StepAttempt, StepRun
from cauce.engine.infrastructure.store import DjangoRunStore
from tests.integration.engine.conftest import Harness, edge, node, steps

pytestmark = pytest.mark.django_db(transaction=True)


def race(*calls: Callable[[], Any]) -> list[Any]:
    """Corre las funciones a la vez, cada una en su hilo y su conexión."""
    barrier = threading.Barrier(len(calls))
    results: list[Any] = [None] * len(calls)
    errors: list[Exception] = []

    def runner(index: int, call: Callable[[], Any]) -> None:
        barrier.wait()
        try:
            results[index] = call()
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=runner, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    return results


def test_two_workers_cannot_claim_the_same_step(harness: Harness) -> None:
    run_id = harness.start(harness.publish(node("a")))
    step_id = harness.dispatcher.ready[0]
    store, now = DjangoRunStore(), harness.clock()
    until = now + timedelta(minutes=1)
    claims = race(*(lambda i=i: store.claim(step_id, f"w{i}", now, until) for i in range(4)))
    assert sum(claim is not None for claim in claims) == 1
    assert StepAttempt.objects.filter(step_run_id=step_id).count() == 1
    assert steps(run_id)["inicio"].attempts == 1


def test_two_parents_finishing_together_release_the_child_once(harness: Harness) -> None:
    version = harness.publish(
        node("a"),
        node("b"),
        node("unir"),
        edges=(edge("inicio", "a"), edge("inicio", "b"), edge("a", "unir"), edge("b", "unir")),
    )
    run_id = harness.start(version)
    store, now = DjangoRunStore(), harness.clock()
    race(lambda: store.resolve(run_id, "unir", True), lambda: store.resolve(run_id, "unir", True))
    unir = StepRun.objects.get(run_id=run_id, node_key="unir")
    assert (unir.remaining_deps, unir.taken_deps) == (0, 2)
    taken = race(lambda: store.take_ready(run_id, now), lambda: store.take_ready(run_id, now))
    released = [step for ready, _ in taken for step in ready]
    assert released.count(unir.id) == 1


def test_simultaneous_starts_respect_the_limit(harness: Harness) -> None:
    version = harness.publish(node("a"), max_concurrency=1)
    race(*(lambda: harness.engine.start(version, {}) for _ in range(6)))
    assert Run.objects.filter(status="running").count() == 1
    assert Run.objects.filter(status="queued").count() == 5


def test_parents_with_children_in_opposite_order_do_not_deadlock(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = [f"h{i}" for i in range(4)]
    version = harness.publish(
        node("a"),
        node("b"),
        *(node(key) for key in children),
        edges=(
            edge("inicio", "a"),
            edge("inicio", "b"),
            *(edge(parent, key) for parent in "ab" for key in children),
        ),
    )
    outgoing = harness.engine.plan(version).outgoing
    outgoing["b"] = tuple(reversed(outgoing["a"]))
    resolve = harness.engine.store.resolve

    def slow_resolve(run_id: UUID, node_key: str, taken: bool) -> tuple[int, int] | None:
        time.sleep(0.05)  # da tiempo a que los dos se crucen
        return resolve(run_id, node_key, taken)

    monkeypatch.setattr(harness.engine.store, "resolve", slow_resolve)
    run_id = harness.start(version)
    harness.engine.execute(harness.dispatcher.ready.pop(0), "w")
    first, second = harness.dispatcher.ready
    harness.dispatcher.ready.clear()
    race(
        partial(harness.engine.execute, first, "w1"),
        partial(harness.engine.execute, second, "w2"),
    )
    harness.drain()
    found = steps(run_id)
    assert Run.objects.get(id=run_id).status == "succeeded"
    assert {found[key].attempts for key in children} == {1}


def test_simultaneous_duplicates_create_one_run(harness: Harness) -> None:
    version = harness.publish(node("a"))
    results = race(
        *(lambda: harness.engine.start(version, {}, idempotency_key="evento") for _ in range(6))
    )
    assert len({run_id for run_id, _ in results}) == 1
    assert sum(created for _, created in results) == 1
    assert Run.objects.count() == 1
