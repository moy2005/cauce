"""Implementación con el ORM de `WorkspaceStore`. Cada consulta filtra por espacio."""

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string

from cauce.workspaces.domain.policy import Action, Role
from cauce.workspaces.domain.workspaces import (
    InvitationInfo,
    MemberInfo,
    TokenInfo,
    WorkspaceInfo,
)
from cauce.workspaces.infrastructure.models import (
    ApiToken,
    ApiTokenScope,
    Invitation,
    Membership,
    Workspace,
)

# Escribir `last_used_at` en cada petición sería una escritura por llamada; basta con esto.
TOKEN_TOUCH_INTERVAL = timedelta(minutes=1)


def _info(workspace: Workspace) -> WorkspaceInfo:
    return WorkspaceInfo(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        retention_days=workspace.retention_days,
    )


def _invitation(invitation: Invitation) -> InvitationInfo:
    return InvitationInfo(
        id=invitation.id,
        email=invitation.email,
        role=Role(invitation.role),
        expires_at=invitation.expires_at,
        workspace=_info(invitation.workspace),
    )


def _token(token: ApiToken) -> TokenInfo:
    return TokenInfo(
        id=token.id,
        name=token.name,
        prefix=token.prefix,
        scopes=tuple(sorted(Action(scope.scope) for scope in token.scopes.all())),
        created_by=token.created_by_id,
        created_at=token.created_at,
        expires_at=token.expires_at,
        last_used_at=token.last_used_at,
    )


class DjangoWorkspaceStore:
    # Espacios

    def slug_exists(self, slug: str) -> bool:
        return Workspace.objects.filter(slug=slug).exists()

    @transaction.atomic
    def create_with_owner(
        self, name: str, slug: str, owner_id: UUID, now: datetime
    ) -> WorkspaceInfo:
        workspace = Workspace.objects.create(name=name, slug=slug, created_at=now)
        Membership.objects.create(
            workspace=workspace, user_id=owner_id, role=Role.OWNER, joined_at=now
        )
        return _info(workspace)

    def get_by_slug(self, slug: str) -> WorkspaceInfo | None:
        workspace = Workspace.objects.filter(slug=slug).first()
        return _info(workspace) if workspace else None

    def rename(self, workspace_id: UUID, name: str) -> None:
        Workspace.objects.filter(id=workspace_id).update(name=name)

    def set_retention(self, workspace_id: UUID, days: int) -> None:
        Workspace.objects.filter(id=workspace_id).update(retention_days=days)

    def owned_count(self, user_id: UUID) -> int:
        return Membership.objects.filter(user_id=user_id, role=Role.OWNER).count()

    def delete(self, workspace_id: UUID) -> None:
        with transaction.atomic():
            # Primero se bloquea la fila: nadie agrega miembros o tokens a medio borrar.
            Workspace.objects.select_for_update().filter(id=workspace_id).first()
            Workspace.objects.filter(id=workspace_id).delete()

    def list_for_user(self, user_id: UUID) -> list[tuple[WorkspaceInfo, Role]]:
        memberships = (
            Membership.objects.filter(user_id=user_id)
            .select_related("workspace")
            .order_by("workspace__name")
        )
        return [(_info(m.workspace), Role(m.role)) for m in memberships]

    # Membresías

    def role_of(self, workspace_id: UUID, user_id: UUID) -> Role | None:
        role = (
            Membership.objects.for_workspace(workspace_id)
            .filter(user_id=user_id, user__is_active=True)
            .values_list("role", flat=True)
            .first()
        )
        return Role(role) if role else None

    def members(self, workspace_id: UUID) -> list[MemberInfo]:
        memberships = (
            Membership.objects.for_workspace(workspace_id)
            .select_related("user")
            .order_by("user__full_name", "user__email")
        )
        return [
            MemberInfo(
                user_id=m.user_id,
                email=m.user.email,
                full_name=m.user.full_name,
                role=Role(m.role),
                joined_at=m.joined_at,
            )
            for m in memberships
        ]

    def lock_owner_ids(self, workspace_id: UUID) -> list[UUID]:
        """Bloquea las filas de propietarios hasta el final de la transacción.

        Evita que dos propietarios se quiten el rol a la vez y el espacio quede sin ninguno.
        """
        return list(
            Membership.objects.for_workspace(workspace_id)
            .filter(role=Role.OWNER)
            .select_for_update()
            .values_list("user_id", flat=True)
        )

    def add_member(self, workspace_id: UUID, user_id: UUID, role: Role, now: datetime) -> None:
        Membership.objects.create(
            workspace_id=workspace_id, user_id=user_id, role=role, joined_at=now
        )

    def set_role(self, workspace_id: UUID, user_id: UUID, role: Role) -> bool:
        updated = (
            Membership.objects.for_workspace(workspace_id).filter(user_id=user_id).update(role=role)
        )
        return updated == 1

    def remove_member(self, workspace_id: UUID, user_id: UUID) -> bool:
        deleted, _ = Membership.objects.for_workspace(workspace_id).filter(user_id=user_id).delete()
        return deleted > 0

    # Invitaciones

    @transaction.atomic
    def replace_open_invitation(
        self,
        workspace_id: UUID,
        email: str,
        role: Role,
        token_hash: str,
        invited_by: UUID,
        now: datetime,
        expires_at: datetime,
    ) -> UUID:
        Invitation.objects.for_workspace(workspace_id).filter(
            email__iexact=email, accepted_at__isnull=True, revoked_at__isnull=True
        ).update(revoked_at=now)
        invitation = Invitation.objects.create(
            workspace_id=workspace_id,
            email=email,
            role=role,
            token_sha256=token_hash,
            invited_by_id=invited_by,
            created_at=now,
            expires_at=expires_at,
        )
        return invitation.id

    def find_open_invitation(self, token_hash: str, now: datetime) -> InvitationInfo | None:
        invitation = (
            Invitation.objects.select_related("workspace")
            .filter(
                token_sha256=token_hash,
                accepted_at__isnull=True,
                revoked_at__isnull=True,
                expires_at__gt=now,
            )
            .first()
        )
        return _invitation(invitation) if invitation else None

    def mark_invitation_accepted(self, invitation_id: UUID, now: datetime) -> bool:
        """Condicional y atómico: si dos personas usan el enlace a la vez, solo una gana."""
        updated = Invitation.objects.filter(
            id=invitation_id, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
        ).update(accepted_at=now)
        return updated == 1

    def open_invitations(self, workspace_id: UUID, now: datetime) -> list[InvitationInfo]:
        invitations = (
            Invitation.objects.for_workspace(workspace_id)
            .select_related("workspace")
            .filter(accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now)
            .order_by("email")
        )
        return [_invitation(invitation) for invitation in invitations]

    def revoke_invitation(
        self, workspace_id: UUID, invitation_id: UUID, now: datetime
    ) -> InvitationInfo | None:
        invitation = (
            Invitation.objects.for_workspace(workspace_id)
            .select_related("workspace")
            .filter(id=invitation_id, accepted_at__isnull=True, revoked_at__isnull=True)
            .first()
        )
        if invitation is None:
            return None
        invitation.revoked_at = now
        invitation.save(update_fields=["revoked_at"])
        return _invitation(invitation)

    # Tokens de API

    @transaction.atomic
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
    ) -> TokenInfo:
        token = ApiToken.objects.create(
            workspace_id=workspace_id,
            name=name,
            prefix=prefix,
            token_sha256=token_hash,
            created_by_id=created_by,
            created_at=now,
            expires_at=expires_at,
        )
        ApiTokenScope.objects.bulk_create(ApiTokenScope(token=token, scope=s) for s in scopes)
        return _token(token)

    def tokens(self, workspace_id: UUID, now: datetime) -> list[TokenInfo]:
        tokens = (
            ApiToken.objects.for_workspace(workspace_id)
            .filter(revoked_at__isnull=True, expires_at__gt=now)
            .prefetch_related("scopes")
            .order_by("-created_at")
        )
        return [_token(token) for token in tokens]

    def revoke_token(self, workspace_id: UUID, token_id: UUID, now: datetime) -> TokenInfo | None:
        token = (
            ApiToken.objects.for_workspace(workspace_id)
            .filter(id=token_id, revoked_at__isnull=True)
            .first()
        )
        if token is None:
            return None
        token.revoked_at = now
        token.save(update_fields=["revoked_at"])
        return _token(token)

    def find_active_token(
        self, token_hash: str, now: datetime
    ) -> tuple[TokenInfo, WorkspaceInfo] | None:
        token = (
            ApiToken.objects.select_related("workspace")
            .prefetch_related("scopes")
            .filter(token_sha256=token_hash, revoked_at__isnull=True, expires_at__gt=now)
            .first()
        )
        return (_token(token), _info(token.workspace)) if token else None

    def touch_token(self, token_id: UUID, now: datetime) -> None:
        ApiToken.objects.filter(id=token_id).filter(
            Q(last_used_at__isnull=True) | Q(last_used_at__lt=now - TOKEN_TOUCH_INTERVAL)
        ).update(last_used_at=now)


class DjangoMailer:
    def send_invitation(
        self, *, to: str, workspace: str, inviter: str, url: str, expires_at: datetime
    ) -> None:
        context = {"workspace": workspace, "inviter": inviter, "url": url, "expires_at": expires_at}
        send_mail(
            subject=f"Te invitaron a «{workspace}» en Cauce",
            message=render_to_string("workspaces/email/invitation.txt", context),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[to],
        )
