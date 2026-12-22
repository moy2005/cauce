"""La entrada pública del motor y su cableado real (Celery con broker en memoria)."""

from typing import Any
from uuid import UUID

import pytest
from django.core.management import call_command

from cauce.engine import api
from cauce.engine.infrastructure.models import Run, StepRun
from cauce.engine.interface import deps
from cauce.engine.interface.tasks import execute_step, reconcile
from cauce.workflows.infrastructure.models import WorkflowVersion
from tests.integration.engine.conftest import Harness, node

pytestmark = pytest.mark.django_db


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[list[UUID]]:
    """Lo que el motor real despacha a Celery, sin broker."""
    calls: list[list[UUID]] = []
    engine = deps.engine()
    monkeypatch.setattr(engine.dispatcher, "dispatch", lambda ids: calls.append(list(ids)))
    monkeypatch.setattr(engine, "on_commit", lambda function: function())
    return calls


def test_start_run_is_idempotent_and_tasks_run_steps(
    harness: Harness, sent: list[list[UUID]]
) -> None:
    version = harness.publish(node("armar", config={"output": {"x": "{{ trigger.x }}"}}))
    run_id, created = api.start_run(version, {"x": 3}, idempotency_key="evento-9")
    again, created_again = api.start_run(version, {"x": 3}, idempotency_key="evento-9")
    assert (run_id, created, created_again) == (again, True, False)
    for _ in range(2):
        step_id = sent.pop(0)[0]
        execute_step(str(step_id))
    assert Run.objects.get(id=run_id).status == "succeeded"
    assert StepRun.objects.get(run_id=run_id, node_key="armar").output == {"x": 3}
    assert (
        api.reconcile()
        == reconcile()
        == {
            "lost": 0,
            "redispatched": 0,
            "resumed": 0,
            "timed_out": 0,
            "purged": 0,
        }
    )


def test_run_workflow_command_queues_for_celery(
    harness: Harness, sent: list[list[UUID]], capsys: pytest.CaptureFixture[Any]
) -> None:
    version = harness.publish(node("a"))
    workflow_id = WorkflowVersion.objects.get(id=version).workflow_id
    call_command("run_workflow", str(workflow_id))
    assert "en cola" in capsys.readouterr().out
    assert len(sent) == 1
