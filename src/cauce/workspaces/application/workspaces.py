"""Crear, renombrar, borrar y listar espacios de trabajo."""

from datetime import datetime
from uuid import UUID

from django.db import transaction

from cauce.audit.api import record_event
from cauce.workspaces.application.access import authorize
from cauce.workspaces.application.ports import WorkspaceStore
from cauce.workspaces.domain.errors import NameMismatchError, TooManyWorkspacesError
from cauce.workspaces.domain.policy import Action, Role
from cauce.workspaces.domain.workspaces import (
    MAX_OWNED,
    RETENTION_CHOICES,
    Access,
    Actions,
    WorkspaceInfo,
    base_slug,
    slug_with_suffix,
)


def create_workspace(
    name: str, *, user_id: UUID, ip: str, now: datetime, store: WorkspaceStore
) -> WorkspaceInfo:
    if store.owned_count(user_id) >= MAX_OWNED:
        raise TooManyWorkspacesError
    name = name.strip()
    slug = base_slug(name)
    while store.slug_exists(slug):
        slug = slug_with_suffix(name)
    workspace = store.create_with_owner(name, slug, user_id, now)
    record_event(
        Actions.WORKSPACE_CREATED,
        workspace_id=workspace.id,
        actor_id=user_id,
        target_type="workspace",
        target_id=str(workspace.id),
        metadata={"name": name},
        ip=ip or None,
    )
    return workspace


def my_workspaces(user_id: UUID, *, store: WorkspaceStore) -> list[tuple[WorkspaceInfo, Role]]:
    return store.list_for_user(user_id)


def rename_workspace(access: Access, name: str, *, ip: str, store: WorkspaceStore) -> None:
    authorize(access, Action.WORKSPACE_RENAME)
    name = name.strip()
    if name == access.workspace.name:
        return
    store.rename(access.workspace.id, name)
    record_event(
        Actions.WORKSPACE_RENAMED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="workspace",
        target_id=str(access.workspace.id),
        metadata={"before": access.workspace.name, "after": name},
        ip=ip or None,
    )


def change_retention(access: Access, days: int, *, ip: str, store: WorkspaceStore) -> None:
    """Cuántos días se guardan las ejecuciones terminadas. Bajar el plazo borra lo que ya
    lo pasó, en la siguiente vuelta del reconciliador."""
    authorize(access, Action.WORKSPACE_RENAME)
    if days not in RETENTION_CHOICES:
        raise ValueError(f"Plazo no permitido: {days}")
    if days == access.workspace.retention_days:
        return
    store.set_retention(access.workspace.id, days)
    record_event(
        Actions.RETENTION_CHANGED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="workspace",
        target_id=str(access.workspace.id),
        metadata={"before": access.workspace.retention_days, "after": days},
        ip=ip or None,
    )


@transaction.atomic
def delete_workspace(access: Access, confirmation: str, *, ip: str, store: WorkspaceStore) -> None:
    """Borra el espacio y todo lo suyo. La bitácora se conserva (no tiene llave foránea)."""
    authorize(access, Action.WORKSPACE_DELETE)
    if confirmation.strip() != access.workspace.name:
        raise NameMismatchError
    store.delete(access.workspace.id)
    record_event(
        Actions.WORKSPACE_DELETED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="workspace",
        target_id=str(access.workspace.id),
        metadata={"name": access.workspace.name},
        ip=ip or None,
    )
