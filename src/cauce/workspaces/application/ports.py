"""Lo que los casos de uso necesitan del exterior. `infrastructure` lo implementa."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from cauce.workspaces.domain.policy import Action, Role
from cauce.workspaces.domain.workspaces import (
    InvitationInfo,
    MemberInfo,
    TokenInfo,
    WorkspaceInfo,
)


class WorkspaceStore(Protocol):
    # Espacios
    def slug_exists(self, slug: str) -> bool: ...
    def create_with_owner(
        self, name: str, slug: str, owner_id: UUID, now: datetime
    ) -> WorkspaceInfo: ...
    def get_by_slug(self, slug: str) -> WorkspaceInfo | None: ...
    def rename(self, workspace_id: UUID, name: str) -> None: ...
    def delete(self, workspace_id: UUID) -> None: ...
    def list_for_user(self, user_id: UUID) -> list[tuple[WorkspaceInfo, Role]]: ...

    # Membresías
    def role_of(self, workspace_id: UUID, user_id: UUID) -> Role | None: ...
    def members(self, workspace_id: UUID) -> list[MemberInfo]: ...
    def lock_owner_ids(self, workspace_id: UUID) -> list[UUID]: ...
    def add_member(self, workspace_id: UUID, user_id: UUID, role: Role, now: datetime) -> None: ...
    def set_role(self, workspace_id: UUID, user_id: UUID, role: Role) -> bool: ...
    def remove_member(self, workspace_id: UUID, user_id: UUID) -> bool: ...

    # Invitaciones
    def replace_open_invitation(
        self,
        workspace_id: UUID,
        email: str,
        role: Role,
        token_hash: str,
        invited_by: UUID,
        now: datetime,
        expires_at: datetime,
    ) -> UUID: ...
    def find_open_invitation(self, token_hash: str, now: datetime) -> InvitationInfo | None: ...
    def mark_invitation_accepted(self, invitation_id: UUID, now: datetime) -> bool: ...
    def open_invitations(self, workspace_id: UUID, now: datetime) -> list[InvitationInfo]: ...
    def revoke_invitation(
        self, workspace_id: UUID, invitation_id: UUID, now: datetime
    ) -> InvitationInfo | None: ...

    # Tokens de API
    def create_token(
        self,
        workspace_id: UUID,
        name: str,
        prefix: str,
        token_hash: str,
        scopes: list[Action],
        created_by: UUID,
        now: datetime,
        expires_at: datetime,
    ) -> TokenInfo: ...
    def tokens(self, workspace_id: UUID, now: datetime) -> list[TokenInfo]: ...
    def revoke_token(
        self, workspace_id: UUID, token_id: UUID, now: datetime
    ) -> TokenInfo | None: ...
    def find_active_token(
        self, token_hash: str, now: datetime
    ) -> tuple[TokenInfo, WorkspaceInfo] | None: ...
    def touch_token(self, token_id: UUID, now: datetime) -> None: ...


class Mailer(Protocol):
    def send_invitation(
        self, *, to: str, workspace: str, inviter: str, url: str, expires_at: datetime
    ) -> None: ...
