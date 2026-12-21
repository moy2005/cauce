"""Carreras reales entre hilos con su propia conexión: sin la transacción de la prueba."""

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection

from cauce.engine.infrastructure.models import StepAttempt, StepRun
from cauce.engine.infrastructure.store import DjangoRunStore
from tests.integration.engine.conftest import Harness, edge, node, steps

pytestmark = pytest.mark.django_db(transaction=True)


def race(*calls: Callable[[], Any]) -> list[Any]:
    """Corre las funciones a la vez, cada una en su hilo y su conexión."""
    barrier = threading.Barrier(len(calls))
    results: list[Any] = [None] * len(calls)

    def runner(index: int, call: Callable[[], Any]) -> None:
        barrier.wait()
        try:
            results[index] = call()
        finally:
            connection.close()

    threads = [threading.Thread(target=runner, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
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
