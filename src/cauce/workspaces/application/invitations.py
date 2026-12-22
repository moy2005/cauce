"""Invitar con un rol, revocar y aceptar invitaciones (un solo uso, 7 días)."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from django.db import IntegrityError, transaction

from cauce.audit.api import record_event
from cauce.identity.api import Account, find_account, get_account
from cauce.shared.domain.errors import NotFoundError
from cauce.workspaces.application.access import authorize
from cauce.workspaces.application.ports import Mailer, WorkspaceStore
from cauce.workspaces.domain.errors import (
    AlreadyMemberError,
    EmailNotVerifiedError,
    GuestLimitError,
    InvalidInvitationError,
    InvitationEmailMismatchError,
)
from cauce.workspaces.domain.policy import Action, Role
from cauce.workspaces.domain.secrets import new_invitation_token, sha256
from cauce.workspaces.domain.workspaces import Access, Actions, InvitationInfo, WorkspaceInfo

INVITATION_LIFETIME = timedelta(days=7)

# Convierte el token en la dirección completa del enlace de aceptación.
type LinkBuilder = Callable[[str], str]


def invite(
    access: Access,
    email: str,
    role: Role,
    *,
    ip: str,
    now: datetime,
    store: WorkspaceStore,
    mailer: Mailer,
    link_for: LinkBuilder,
    require_verified: bool,
) -> str:
    """Devuelve el enlace para mostrarlo una vez a quien invita (por si el correo no llega).

    Con correo configurado, solo invita quien confirmó el suyo: si no, cualquiera usaría a
    Cauce para escribirle a desconocidos."""
    authorize(access, Action.MEMBERS_MANAGE)
    inviter = get_account(access.user_id)
    if inviter is None or inviter.is_guest:
        raise GuestLimitError
    if require_verified and not inviter.email_verified:
        raise EmailNotVerifiedError
    email = email.strip().lower()
    existing = find_account(email)
    if existing and store.role_of(access.workspace.id, existing.id) is not None:
        raise AlreadyMemberError
    token = new_invitation_token()
    expires_at = now + INVITATION_LIFETIME
    invitation_id = store.replace_open_invitation(
        access.workspace.id, email, role, sha256(token), access.user_id, now, expires_at
    )
    url = link_for(token)
    mailer.send_invitation(
        to=email,
        workspace=access.workspace.name,
        inviter=inviter.full_name,
        url=url,
        expires_at=expires_at,
    )
    record_event(
        Actions.INVITATION_SENT,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="invitation",
        target_id=str(invitation_id),
        metadata={"email": email, "role": role},
        ip=ip or None,
    )
    return url


def open_invitations(
    access: Access, *, now: datetime, store: WorkspaceStore
) -> list[InvitationInfo]:
    authorize(access, Action.MEMBERS_MANAGE)
    return store.open_invitations(access.workspace.id, now)


def revoke_invitation(
    access: Access, invitation_id: UUID, *, ip: str, now: datetime, store: WorkspaceStore
) -> None:
    authorize(access, Action.MEMBERS_MANAGE)
    invitation = store.revoke_invitation(access.workspace.id, invitation_id, now)
    if invitation is None:
        raise NotFoundError
    record_event(
        Actions.INVITATION_REVOKED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="invitation",
        target_id=str(invitation_id),
        metadata={"email": invitation.email},
        ip=ip or None,
    )


def preview_invitation(token: str, *, now: datetime, store: WorkspaceStore) -> InvitationInfo:
    invitation = store.find_open_invitation(sha256(token), now)
    if invitation is None:
        raise InvalidInvitationError
    return invitation


@transaction.atomic
def accept_invitation(
    token: str, account: Account, *, ip: str, now: datetime, store: WorkspaceStore
) -> WorkspaceInfo:
    invitation = preview_invitation(token, now=now, store=store)
    if invitation.email.lower() != account.email.lower():
        raise InvitationEmailMismatchError
    if store.role_of(invitation.workspace.id, account.id) is not None:
        raise AlreadyMemberError
    if not store.mark_invitation_accepted(invitation.id, now):
        raise InvalidInvitationError
    try:
        with transaction.atomic():
            store.add_member(invitation.workspace.id, account.id, invitation.role, now)
    except IntegrityError as error:  # Otra pestaña la aceptó al mismo tiempo.
        raise AlreadyMemberError from error
    record_event(
        Actions.INVITATION_ACCEPTED,
        workspace_id=invitation.workspace.id,
        actor_id=account.id,
        target_type="invitation",
        target_id=str(invitation.id),
        metadata={"email": account.email, "role": invitation.role},
        ip=ip or None,
    )
    return invitation.workspace
