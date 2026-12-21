"""Cambiar roles y quitar miembros, sin dejar nunca un espacio sin propietario."""

from uuid import UUID

from django.db import transaction

from cauce.audit.api import record_event
from cauce.shared.domain.errors import NotFoundError
from cauce.workspaces.application.access import authorize
from cauce.workspaces.application.ports import WorkspaceStore
from cauce.workspaces.domain.errors import LastOwnerError
from cauce.workspaces.domain.policy import Action, Role
from cauce.workspaces.domain.workspaces import Access, Actions, MemberInfo


def list_members(access: Access, *, store: WorkspaceStore) -> list[MemberInfo]:
    authorize(access, Action.MEMBERS_VIEW)
    return store.members(access.workspace.id)


def _member(access: Access, user_id: UUID, store: WorkspaceStore) -> MemberInfo:
    for member in store.members(access.workspace.id):
        if member.user_id == user_id:
            return member
    raise NotFoundError


def _ensure_owner_remains(access: Access, user_id: UUID, store: WorkspaceStore) -> None:
    owners = store.lock_owner_ids(access.workspace.id)
    if owners == [user_id]:
        raise LastOwnerError


@transaction.atomic
def change_role(
    access: Access, user_id: UUID, role: Role, *, ip: str, store: WorkspaceStore
) -> None:
    authorize(access, Action.MEMBERS_MANAGE)
    member = _member(access, user_id, store)
    if member.role == role:
        return
    if member.role == Role.OWNER:
        _ensure_owner_remains(access, user_id, store)
    store.set_role(access.workspace.id, user_id, role)
    record_event(
        Actions.MEMBER_ROLE_CHANGED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="user",
        target_id=str(user_id),
        metadata={"email": member.email, "before": member.role, "after": role},
        ip=ip or None,
    )


@transaction.atomic
def remove_member(access: Access, user_id: UUID, *, ip: str, store: WorkspaceStore) -> None:
    """Quitar a otra persona exige administrar miembros; salir uno mismo, no."""
    if user_id != access.user_id:
        authorize(access, Action.MEMBERS_MANAGE)
    member = _member(access, user_id, store)
    if member.role == Role.OWNER:
        _ensure_owner_remains(access, user_id, store)
    store.remove_member(access.workspace.id, user_id)
    record_event(
        Actions.MEMBER_REMOVED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="user",
        target_id=str(user_id),
        metadata={"email": member.email, "role": member.role, "left": user_id == access.user_id},
        ip=ip or None,
    )
