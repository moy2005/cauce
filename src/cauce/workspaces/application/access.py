"""Resolver quién entra a qué espacio y comprobar permisos."""

from uuid import UUID

from cauce.shared.domain.errors import NotFoundError
from cauce.workspaces.application.ports import WorkspaceStore
from cauce.workspaces.domain.errors import PermissionDeniedError
from cauce.workspaces.domain.policy import Action
from cauce.workspaces.domain.workspaces import Access


def get_access(slug: str, user_id: UUID, *, store: WorkspaceStore) -> Access:
    """404 tanto si el espacio no existe como si la persona no es miembro: no se revela."""
    workspace = store.get_by_slug(slug)
    role = store.role_of(workspace.id, user_id) if workspace else None
    if workspace is None or role is None:
        raise NotFoundError
    return Access(workspace=workspace, user_id=user_id, role=role)


def authorize(access: Access, action: Action) -> None:
    if not access.can(action):
        raise PermissionDeniedError
