"""Única entrada pública del módulo `workspaces` para los demás módulos."""

from datetime import datetime
from uuid import UUID

from cauce.workspaces.application import access as access_rules
from cauce.workspaces.application import workspaces
from cauce.workspaces.application.access import authorize
from cauce.workspaces.domain.errors import PermissionDeniedError
from cauce.workspaces.domain.policy import Action, Role, can
from cauce.workspaces.domain.workspaces import RETENTION_CHOICES, Access, WorkspaceInfo
from cauce.workspaces.infrastructure.models import TenantQuerySet
from cauce.workspaces.interface import deps
from cauce.workspaces.interface.access import workspace_view
from cauce.workspaces.interface.api_views import TokenApiView


def get_access(slug: str, user_id: UUID) -> Access:
    return access_rules.get_access(slug, user_id, store=deps.store)


def create_workspace(name: str, *, user_id: UUID, ip: str, now: datetime) -> WorkspaceInfo:
    return workspaces.create_workspace(name, user_id=user_id, ip=ip, now=now, store=deps.store)


def delete_owned_workspaces(user_id: UUID) -> int:
    """Para las cuentas de la demostración, que se borran con todo lo suyo."""
    owned = [info for info, role in deps.store.list_for_user(user_id) if role is Role.OWNER]
    for info in owned:
        deps.store.delete(info.id)
    return len(owned)


__all__ = [
    "RETENTION_CHOICES",
    "Access",
    "Action",
    "PermissionDeniedError",
    "Role",
    "TenantQuerySet",
    "TokenApiView",
    "WorkspaceInfo",
    "authorize",
    "can",
    "create_workspace",
    "delete_owned_workspaces",
    "get_access",
    "workspace_view",
]
