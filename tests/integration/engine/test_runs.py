"""Acciones de una persona sobre ejecuciones: permisos, aislamiento y bitácora."""

from uuid import UUID, uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from cauce.audit.infrastructure.models import AuditEvent
from cauce.engine.application import runs
from cauce.engine.domain.runs import NotPublishedError
from cauce.engine.infrastructure.models import Run
from cauce.shared.api import NotFoundError
from cauce.workflows.domain.definition import starter
from cauce.workflows.infrastructure.models import WorkflowVersion
from cauce.workflows.infrastructure.store import DjangoWorkflowStore
from cauce.workspaces.api import Access, WorkspaceInfo
from cauce.workspaces.domain.errors import PermissionDeniedError
from cauce.workspaces.domain.policy import Role
from tests.conftest import MakeUser, MakeWorkspace
from tests.integration.engine.conftest import Harness, node, steps

pytestmark = pytest.mark.django_db


def access(harness: Harness, role: Role, workspace_id: UUID | None = None) -> Access:
    ws = harness.workspace
    return Access(WorkspaceInfo(workspace_id or ws.id, ws.name, ws.slug), harness.owner.id, role)


def workflow_of(_harness: Harness, version_id: UUID) -> UUID:
    return WorkflowVersion.objects.get(id=version_id).workflow_id


def test_operator_runs_cancels_and_retries(harness: Harness) -> None:
    operator = access(harness, Role.OPERATOR)
    version = harness.publish(node("a"), node("b"))
    run_id = runs.run_now(
        operator, workflow_of(harness, version), {"x": 1}, ip="1.2.3.4", engine=harness.engine
    )
    runs.cancel_run(operator, run_id, ip="", engine=harness.engine)
    child = runs.retry_run(operator, run_id, ip="", engine=harness.engine)
    harness.drain()
    run, found = runs.get_run(operator, child, engine=harness.engine)
    assert run.status == "succeeded"
    assert run.parent_id == run_id
    assert len(found) == 3
    actions = list(
        AuditEvent.objects.filter(workspace_id=harness.workspace.id).values_list(
            "action", flat=True
        )
    )
    assert {"run.started", "run.cancelled", "run.retried"} <= set(actions)


def test_viewer_only_looks(harness: Harness) -> None:
    viewer = access(harness, Role.VIEWER)
    run_id = harness.start(harness.publish(node("a")))
    runs.get_run(viewer, run_id, engine=harness.engine)
    with pytest.raises(PermissionDeniedError):
        runs.cancel_run(viewer, run_id, ip="", engine=harness.engine)
    with pytest.raises(PermissionDeniedError):
        runs.retry_run(viewer, run_id, ip="", engine=harness.engine)


def test_runs_of_another_workspace_are_not_found(
    harness: Harness, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    run_id = harness.start(harness.publish(node("a")))
    other = make_workspace(make_user())
    stranger = access(harness, Role.OWNER, workspace_id=other.id)
    for action in (
        lambda: runs.get_run(stranger, run_id, engine=harness.engine),
        lambda: runs.cancel_run(stranger, run_id, ip="", engine=harness.engine),
        lambda: runs.retry_run(stranger, run_id, ip="", engine=harness.engine),
    ):
        with pytest.raises(NotFoundError):
            action()
    assert Run.objects.get(id=run_id).status == "running"


def test_unpublished_workflow_cannot_run(harness: Harness) -> None:
    info = DjangoWorkflowStore().create(
        harness.workspace.id, "Borrador", harness.owner.id, harness.clock(), starter()
    )
    with pytest.raises(NotPublishedError):
        runs.run_now(access(harness, Role.OWNER), info.id, {}, ip="", engine=harness.engine)


def test_run_workflow_command_inline(harness: Harness, capsys: pytest.CaptureFixture[str]) -> None:
    version = harness.publish(node("armar", config={"output": {"hola": "{{ trigger.nombre }}"}}))
    call_command(
        "run_workflow",
        str(workflow_of(harness, version)),
        "--input",
        '{"nombre": "Ana"}',
        "--inline",
    )
    out = capsys.readouterr().out
    assert ": succeeded" in out
    assert "armar: succeeded" in out
    run = Run.objects.get()
    assert steps(run)["armar"].output == {"hola": "Ana"}
    with pytest.raises(CommandError):
        call_command("run_workflow", str(uuid4()))
    with pytest.raises(CommandError):
        call_command("run_workflow", str(uuid4()), "--input", "{mal")
