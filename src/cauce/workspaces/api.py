"""Única entrada pública del módulo `workspaces` para los demás módulos."""

from cauce.workspaces.application.access import authorize, get_access
from cauce.workspaces.domain.errors import PermissionDeniedError
from cauce.workspaces.domain.policy import Action, Role, can
from cauce.workspaces.domain.workspaces import Access, WorkspaceInfo
from cauce.workspaces.interface.access import workspace_view

__all__ = [
    "Access",
    "Action",
    "PermissionDeniedError",
    "Role",
    "WorkspaceInfo",
    "authorize",
    "can",
    "get_access",
    "workspace_view",
]
