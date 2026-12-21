"""Única entrada pública del módulo `workspaces` para los demás módulos."""

from cauce.workspaces.application.access import authorize, get_access
from cauce.workspaces.domain.errors import PermissionDeniedError
from cauce.workspaces.domain.policy import Action, Role, can
from cauce.workspaces.domain.workspaces import Access, WorkspaceInfo
from cauce.workspaces.infrastructure.models import TenantQuerySet
from cauce.workspaces.interface.access import workspace_view
from cauce.workspaces.interface.api_views import TokenApiView

__all__ = [
    "Access",
    "Action",
    "PermissionDeniedError",
    "Role",
    "TenantQuerySet",
    "TokenApiView",
    "WorkspaceInfo",
    "authorize",
    "can",
    "get_access",
    "workspace_view",
]
