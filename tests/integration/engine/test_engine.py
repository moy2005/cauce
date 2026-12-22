"""El motor de punta a punta sobre PostgreSQL (PLAN.md §5)."""

import json

import pytest

from cauce.engine.domain.runs import Finish, RunFinishedError, RunNotRetryableError
from cauce.engine.infrastructure.models import Run, StepAttempt, StepRun
from tests.integration.engine.conftest import (
    SECRET,
    Harness,
    attempts,
    edge,
    node,
    reply,
    steps,
)

pytestmark = pytest.mark.django_db


class TestHappyPath:
    def test_a_chain_passes_data_along(self, harness: Harness) -> None:
        run = harness.run(
            node("armar", config={"output": {"saludo": "Hola {{ trigger.nombre }}"}}),
            node("copiar", config={"output": {"otra_vez": "{{ nodes.armar.output.saludo }}"}}),
            data={"nombre": "Ana"},
        )
        assert run.status == "succeeded"
        assert run.started_at is not None
        assert run.finished_at is not None
        found = steps(run)
        assert found["inicio"].output == {"nombre": "Ana"}
        assert found["copiar"].output == {"otra_vez": "Hola Ana"}
        assert {s.status for s in found.values()} == {"succeeded"}
        assert [a.outcome for a in attempts(found["armar"])] == ["succeeded"]

    def test_parallel_branches_join_once(self, harness: Harness) -> None:
        version = harness.publish(
            node("a"),
            node("b"),
            node(
                "unir",
                config={
                    "output": {"a": "{{ nodes.a.output.paso }}", "b": "{{ nodes.b.output.paso }}"}
                },
            ),
            edges=(edge("inicio", "a"), edge("inicio", "b"), edge("a", "unir"), edge("b", "unir")),
        )
        run_id = harness.start(version)
        assert harness.dispatcher.ready == [steps(run_id)["inicio"].id]
        harness.engine.execute(harness.dispatcher.ready.pop(0), "prueba")
        assert len(harness.dispatcher.ready) == 2  # a y b salen juntos
        harness.drain()
        found = steps(run_id)
        assert found["unir"].output == {"a": "a", "b": "b"}
        assert found["unir"].attempts == 1

    def test_idempotency_key_avoids_duplicate_runs(self, harness: Harness) -> None:
        version = harness.publish(node("a"))
        first, created = harness.engine.start(version, {}, idempotency_key="evento-1")
        again, created_again = harness.engine.start(version, {}, idempotency_key="evento-1")
        assert (first, created, created_again) == (again, True, False)
        assert Run.objects.count() == 1

    def test_duplicate_delivery_runs_a_step_once(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("a")))
        first = harness.dispatcher.ready[0]
        harness.dispatcher.ready.append(first)  # el broker entregó dos veces
        harness.drain()
        assert steps(run_id)["inicio"].attempts == 1
        assert StepAttempt.objects.filter(step_run_id=first).count() == 1


class TestRouting:
    def test_conditions_choose_a_branch_and_the_other_is_skipped(self, harness: Harness) -> None:
        run = harness.run(
            node("es_grande", "condition", config={"value": "{{ trigger.total > 100 }}"}),
            node("vip"),
            node("normal"),
            node("fin"),
            node("despues_de_normal"),
            data={"total": 500},
            edges=(
                edge("inicio", "es_grande"),
                edge("es_grande", "vip", condition="nodes.es_grande.output.result"),
                edge("es_grande", "normal", condition="not nodes.es_grande.output.result"),
                edge("normal", "despues_de_normal"),
                edge("vip", "fin"),
                edge("normal", "fin"),
            ),
        )
        found = steps(run)
        assert run.status == "succeeded"
        assert found["vip"].status == "succeeded"
        assert found["normal"].status == "skipped"
        assert found["despues_de_normal"].status == "skipped"  # el salto se propaga
        assert found["fin"].status == "succeeded"  # basta una arista tomada

    def test_filter_stops_its_branch(self, harness: Harness) -> None:
        run = harness.run(
            node("solo_mx", "filter", config={"value": "{{ trigger.pais == 'MX' }}"}),
            node("enviar"),
            data={"pais": "AR"},
        )
        found = steps(run)
        assert run.status == "succeeded"
        assert (found["solo_mx"].status, found["solo_mx"].stopped) == ("succeeded", True)
        assert found["enviar"].status == "skipped"

    def test_a_condition_that_cannot_be_evaluated_fails_the_step(self, harness: Harness) -> None:
        run = harness.run(
            node("a"),
            node("b"),
            edges=(edge("inicio", "a"), edge("a", "b", condition="nodes.a.output.no_existe")),
        )
        assert run.status == "failed"
        assert steps(run)["a"].error_code == "condition_error"


class TestErrors:
    def test_error_branch_receives_the_error(self, harness: Harness) -> None:
        harness.http.responses = [reply(404, b'{"error": "no"}')]
        run = harness.run(
            node("pedir", "http_request", config={"url": "https://api.ejemplo.com/x"}),
            node("bien"),
            node("avisar", config={"output": {"motivo": "{{ nodes.pedir.error.code }}"}}),
            edges=(
                edge("inicio", "pedir"),
                edge("pedir", "bien"),
                edge("pedir", "avisar", kind="error"),
            ),
        )
        found = steps(run)
        assert run.status == "succeeded"
        assert found["pedir"].status == "failed"
        assert found["bien"].status == "skipped"
        assert found["avisar"].output == {"motivo": "http_404"}

    def test_on_error_continue_skips_only_its_descendants(self, harness: Harness) -> None:
        harness.http.responses = [reply(400)]
        run = harness.run(
            node("pedir", "http_request", config={"url": "https://a.com"}, on_error="continue"),
            node("despues"),
            node("aparte"),
            edges=(edge("inicio", "pedir"), edge("pedir", "despues"), edge("inicio", "aparte")),
        )
        found = steps(run)
        assert run.status == "succeeded"
        assert (found["pedir"].status, found["despues"].status) == ("failed", "skipped")
        assert found["aparte"].status == "succeeded"

    def test_on_error_stop_fails_the_run_and_cancels_the_rest(self, harness: Harness) -> None:
        harness.http.responses = [reply(422)]
        run = harness.run(
            node("pedir", "http_request", config={"url": "https://a.com"}),
            node("despues"),
        )
        found = steps(run)
        assert run.status == "failed"
        assert run.error_code == "step_failed"
        assert "«pedir»" in run.error_message
        assert found["despues"].status == "cancelled"

    def test_429_waits_retry_after_and_then_succeeds(self, harness: Harness) -> None:
        harness.http.responses = [
            reply(429, headers={"retry-after": "7"}),
            reply(200, b'{"id": 1}'),
        ]
        start = harness.clock()
        run = harness.run(node("pedir", "http_request", config={"url": "https://a.com"}))
        found = steps(run)["pedir"]
        assert run.status == "succeeded"
        assert found.attempts == 2
        assert [(a.outcome, a.http_status) for a in attempts(found)] == [
            ("retry", 429),
            ("succeeded", 200),
        ]
        assert (harness.clock() - start).total_seconds() == 7
        keys = {call["headers"]["Idempotency-Key"] for call in harness.http.calls}
        assert keys == {f"{run.id}:pedir"}  # la misma clave en cada intento

    def test_401_fails_without_retrying(self, harness: Harness) -> None:
        harness.http.responses = [reply(401)]
        run = harness.run(node("pedir", "http_request", config={"url": "https://a.com"}))
        found = steps(run)["pedir"]
        assert (run.status, found.attempts, found.error_code) == ("failed", 1, "http_401")
        assert "credencial" in found.error_message

    def test_transient_errors_run_out_of_retries(self, harness: Harness) -> None:
        harness.http.responses = [reply(503)]
        run = harness.run(
            node("pedir", "http_request", config={"url": "https://a.com"}, retry_max=2)
        )
        found = steps(run)["pedir"]
        assert (run.status, found.attempts) == ("failed", 3)
        assert [a.outcome for a in attempts(found)] == ["retry", "retry", "failed"]
        # Backoff con jitter (azar fijo en 0.5): 2.5 s y luego 5 s.
        assert (harness.clock() - Run.objects.get(id=run.id).created_at).total_seconds() == 7.5

    def test_template_errors_are_permanent(self, harness: Harness) -> None:
        run = harness.run(node("armar", config={"output": {"x": "{{ trigger.falta }}"}}))
        found = steps(run)["armar"]
        assert (found.status, found.attempts, found.error_code) == ("failed", 1, "template_error")

    def test_secrets_never_reach_the_database(self, harness: Harness) -> None:
        harness.http.responses = [reply(200, json.dumps({"eco": SECRET}).encode())]
        run = harness.run(
            node(
                "pedir",
                "http_request",
                config={"url": "https://a.com"},
                credential_id=harness.credential.id,
            )
        )
        found = steps(run)["pedir"]
        assert harness.http.calls[0]["headers"]["Authorization"] == f"Bearer {SECRET}"
        output = found.output
        assert isinstance(output, dict)
        assert SECRET not in json.dumps(output)
        assert output["body"] == {"eco": "•••"}

    def test_huge_outputs_are_replaced_by_a_notice(self, harness: Harness) -> None:
        run = harness.run(node("armar", config={"output": {"x": "{{ 'a' * 70000 }}"}}))
        output = steps(run)["armar"].output
        assert isinstance(output, dict)
        assert "64 KB" in output["_truncado"]


class TestOperations:
    def test_dead_worker_is_detected_and_the_step_retried(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("lento", timeout_s=30)))
        step_id = harness.dispatcher.ready.pop(0)
        harness.engine.execute(step_id, "prueba")  # inicio
        lento = steps(run_id)["lento"]
        harness.dispatcher.ready.clear()
        claim = harness.engine.store.claim(
            lento.id, "worker-muerto", harness.clock(), harness.clock()
        )
        assert claim is not None
        harness.clock.advance(1)
        summary = harness.engine.reconcile()
        assert summary["lost"] == 1
        lento.refresh_from_db()
        assert lento.status == "retrying"
        harness.drain()
        lento.refresh_from_db()
        assert (lento.status, lento.attempts) == ("succeeded", 2)
        assert [a.outcome for a in attempts(lento)] == ["lost", "succeeded"]
        late = harness.engine.store.finish(claim, _ok(), harness.clock())
        assert late is False  # el proceso «muerto» ya no puede escribir

    def test_a_worker_that_dies_on_the_trigger_does_not_fail_the_run(
        self, harness: Harness
    ) -> None:
        run_id = harness.start(harness.publish(node("a")))
        now = harness.clock()
        assert harness.engine.store.claim(harness.dispatcher.ready.pop(0), "muerto", now, now)
        harness.clock.advance(1)
        assert harness.engine.reconcile()["lost"] == 1
        harness.drain()
        assert Run.objects.get(id=run_id).status == "succeeded"

    def test_a_long_wait_is_scheduled_and_not_taken_for_dead(self, harness: Harness) -> None:
        start = harness.clock()
        run_id = harness.start(
            harness.publish(node("esperar", "wait", config={"seconds": 900}), node("fin"))
        )
        for _ in range(2):  # inicio y esperar
            harness.engine.execute(harness.dispatcher.ready.pop(0), "prueba")
        esperar = steps(run_id)["esperar"]
        assert (esperar.status, esperar.lease_until) == ("waiting", None)
        harness.clock.advance(600)  # mucho más que el tiempo límite del paso (30 s)
        summary = harness.engine.reconcile()
        assert (summary["lost"], summary["redispatched"]) == (0, 0)
        harness.engine.execute(esperar.id, "prueba")  # aviso adelantado: no hace nada
        assert steps(run_id)["esperar"].status == "waiting"
        harness.clock.advance(300)
        harness.dispatcher.later.clear()  # y aunque se pierda el aviso, se retoma
        assert harness.engine.reconcile()["redispatched"] == 1
        harness.drain()
        esperar = steps(run_id)["esperar"]
        assert Run.objects.get(id=run_id).status == "succeeded"
        assert (esperar.output, esperar.attempts) == ({"waited_s": 900}, 1)
        assert [a.duration_ms for a in attempts(esperar)] == [900_000]
        assert (harness.clock() - start).total_seconds() == 900

    def test_cancelling_a_wait_closes_its_attempt(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("esperar", "wait", config={"seconds": 60})))
        for _ in range(2):
            harness.engine.execute(harness.dispatcher.ready.pop(0), "prueba")
        harness.engine.cancel(run_id)
        harness.drain()
        esperar = steps(run_id)["esperar"]
        assert esperar.status == "cancelled"
        assert [a.outcome for a in attempts(esperar)] == ["cancelled"]

    def test_a_run_nobody_advances_is_resumed(
        self, harness: Harness, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run_id = harness.start(harness.publish(node("a")))
        # El proceso muere después de guardar «inicio» y antes de avanzar la ejecución.
        monkeypatch.setattr(harness.engine, "on_commit", lambda _function: None)
        harness.drain()
        monkeypatch.setattr(harness.engine, "on_commit", lambda function: function())
        assert steps(run_id)["a"].status == "pending"
        assert harness.engine.reconcile()["resumed"] == 1
        harness.drain()
        assert Run.objects.get(id=run_id).status == "succeeded"

    def test_an_old_attempt_of_the_same_process_cannot_write(self, harness: Harness) -> None:
        harness.start(harness.publish(node("a")))
        harness.engine.execute(harness.dispatcher.ready.pop(0), "w")  # inicio
        step_id, store, now = harness.dispatcher.ready[0], harness.engine.store, harness.clock()
        old = store.claim(step_id, "w", now, now)
        assert old is not None
        harness.clock.advance(1)
        harness.engine.reconcile()
        harness.clock.advance(60)
        new = store.claim(step_id, "w", harness.clock(), harness.clock())
        assert new is not None
        assert new.attempt == 2
        assert store.finish(old, _ok(), harness.clock()) is False
        assert store.finish(new, _ok(), harness.clock()) is True

    def test_lost_messages_are_dispatched_again(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("a")))
        harness.dispatcher.ready.clear()  # Redis perdió el aviso
        harness.clock.advance(300)
        assert harness.engine.reconcile()["redispatched"] == 1
        harness.drain()
        assert Run.objects.get(id=run_id).status == "succeeded"

    def test_cancel(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("a"), node("b")))
        harness.engine.execute(harness.dispatcher.ready.pop(0), "prueba")
        harness.engine.cancel(run_id)
        harness.drain()  # «a» estaba en cola: ya no corre
        run = Run.objects.get(id=run_id)
        assert (run.status, run.error_code) == ("cancelled", "cancelled")
        assert {k: s.status for k, s in steps(run).items()} == {
            "inicio": "succeeded",
            "a": "cancelled",
            "b": "cancelled",
        }
        with pytest.raises(RunFinishedError):
            harness.engine.cancel(run_id)

    def test_retry_from_the_failure_reuses_what_worked(self, harness: Harness) -> None:
        harness.http.responses = [reply(404)]
        version = harness.publish(
            node("armar"),
            node("pedir", "http_request", config={"url": "https://a.com"}),
            node("fin"),
        )
        parent = harness.start(version, {"n": 1})
        harness.drain()
        assert Run.objects.get(id=parent).status == "failed"
        harness.http.responses = [reply(200)]
        child = harness.engine.retry(parent)
        harness.drain()
        run = Run.objects.get(id=child)
        found = steps(child)
        assert (run.status, run.parent_run_id, run.input) == ("succeeded", parent, {"n": 1})
        assert found["armar"].attempts == 0  # reutilizado, no se volvió a correr
        assert found["armar"].output == steps(parent)["armar"].output
        assert found["pedir"].attempts == 1
        assert found["fin"].status == "succeeded"
        with pytest.raises(RunNotRetryableError):
            harness.engine.retry(child)

    def test_concurrency_limit_queues_runs(self, harness: Harness) -> None:
        version = harness.publish(node("a"), max_concurrency=1)
        first = harness.start(version)
        second = harness.start(version)
        assert Run.objects.get(id=second).status == "queued"
        harness.drain()
        assert Run.objects.get(id=first).status == "succeeded"
        assert Run.objects.get(id=second).status == "succeeded"

    def test_runs_that_take_too_long_time_out(self, harness: Harness) -> None:
        run_id = harness.start(harness.publish(node("a")))
        harness.dispatcher.ready.clear()
        harness.clock.advance(3601)
        assert harness.engine.reconcile()["timed_out"] == 1
        run = Run.objects.get(id=run_id)
        assert run.status == "timed_out"
        assert StepRun.objects.filter(run=run, status="cancelled").count() == 2

    def test_after_a_restore_old_runs_do_not_call_anyone(self, harness: Harness) -> None:
        """Una copia guarda ejecuciones a medias: al restaurarla días después, vencen sin que
        sus pasos vuelvan a cobrar o avisar."""
        call = node("cobrar", "http_request", config={"url": "https://api.ejemplo.com/cobrar"})
        run_id = harness.start(harness.publish(call))
        harness.engine.execute(harness.dispatcher.ready.pop(0), "antes de la copia")
        harness.dispatcher.ready.clear()  # la cola no viene en la copia
        harness.clock.advance(3 * 24 * 3600)
        harness.engine.reconcile()
        harness.drain()
        assert Run.objects.get(id=run_id).status == "timed_out"
        assert harness.http.calls == []

    def test_old_runs_are_purged(self, harness: Harness) -> None:
        run = harness.run(node("a"))
        harness.clock.advance(31 * 24 * 3600)
        Run.objects.filter(id=run.id).update(
            finished_at=harness.clock.current.replace(year=2026, month=11)
        )
        assert harness.engine.reconcile()["purged"] == 1
        assert not Run.objects.filter(id=run.id).exists()


def _ok() -> Finish:
    return Finish("succeeded", "succeeded", output={})
