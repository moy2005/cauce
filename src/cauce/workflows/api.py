"""Única entrada pública del módulo `workflows` para los demás módulos."""

from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.datastore.api import ensure_table
from cauce.workflows.application import workflows
from cauce.workflows.domain.definition import Definition, EdgeSpec, NodeSpec
from cauce.workflows.domain.examples import EXAMPLES
from cauce.workflows.domain.workflows import RunnableVersion, VersionInfo, WorkflowInfo
from cauce.workflows.interface import deps
from cauce.workflows.interface.graph_view import GraphView, NodeState
from cauce.workflows.interface.graph_view import build as draw_graph
from cauce.workspaces.api import Access


def runnable_version(version_id: UUID) -> RunnableVersion | None:
    """Una versión publicada con su definición; `None` si no existe o es un borrador."""
    return deps.store.runnable(version_id)


def current_version(workspace_id: UUID, workflow_id: UUID) -> RunnableVersion | None:
    """La última versión publicada del flujo, dentro del espacio."""
    return deps.store.current_runnable(workspace_id, workflow_id)


def list_workflows(workspace_id: UUID) -> list[WorkflowInfo]:
    return deps.store.list(workspace_id)


def workflow_info(workspace_id: UUID, workflow_id: UUID) -> WorkflowInfo | None:
    return deps.store.get(workspace_id, workflow_id)


def latest_version(workflow_id: UUID) -> RunnableVersion | None:
    """Para comandos de operación, sin espacio de trabajo. Las vistas usan `current_version`."""
    return deps.store.latest_runnable(workflow_id)


def create_example(access: Access, key: str, *, ip: str, now: datetime) -> WorkflowInfo:
    return workflows.load_example(
        access, key, ip=ip, now=now, store=deps.store, ensure_table=ensure_table
    )


def publish_workflow(access: Access, workflow_id: UUID, *, ip: str, now: datetime) -> VersionInfo:
    return workflows.publish(
        access, workflow_id, ip=ip, now=now, store=deps.store, credentials=deps.credentials
    )


def sample_input(key: str) -> dict[str, Any]:
    """Los datos de prueba con los que un ejemplo se ejecuta."""
    start = EXAMPLES[key].definition.node("inicio")
    sample: dict[str, Any] = start.config["sample"] if start else {}
    return sample


__all__ = [
    "Definition",
    "EdgeSpec",
    "GraphView",
    "NodeSpec",
    "NodeState",
    "RunnableVersion",
    "VersionInfo",
    "WorkflowInfo",
    "create_example",
    "current_version",
    "draw_graph",
    "latest_version",
    "list_workflows",
    "publish_workflow",
    "runnable_version",
    "sample_input",
    "workflow_info",
]
