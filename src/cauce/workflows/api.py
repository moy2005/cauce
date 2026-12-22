"""Única entrada pública del módulo `workflows` para los demás módulos."""

from uuid import UUID

from cauce.workflows.domain.definition import Definition, EdgeSpec, NodeSpec
from cauce.workflows.domain.workflows import RunnableVersion, WorkflowInfo
from cauce.workflows.interface import deps


def runnable_version(version_id: UUID) -> RunnableVersion | None:
    """Una versión publicada con su definición; `None` si no existe o es un borrador."""
    return deps.store.runnable(version_id)


def current_version(workspace_id: UUID, workflow_id: UUID) -> RunnableVersion | None:
    """La última versión publicada del flujo, dentro del espacio."""
    return deps.store.current_runnable(workspace_id, workflow_id)


def workflow_info(workspace_id: UUID, workflow_id: UUID) -> WorkflowInfo | None:
    return deps.store.get(workspace_id, workflow_id)


def latest_version(workflow_id: UUID) -> RunnableVersion | None:
    """Para comandos de operación, sin espacio de trabajo. Las vistas usan `current_version`."""
    return deps.store.latest_runnable(workflow_id)


__all__ = [
    "Definition",
    "EdgeSpec",
    "NodeSpec",
    "RunnableVersion",
    "WorkflowInfo",
    "current_version",
    "latest_version",
    "runnable_version",
    "workflow_info",
]
