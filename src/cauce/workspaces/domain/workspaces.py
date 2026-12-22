import re
import secrets
import string
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cauce.workspaces.domain.policy import Action, Role, can

SLUG_MAX = 40
# Espacios propios por persona: frena a quien quiera llenar la base.
MAX_OWNED = 20
# Días que se guardan las ejecuciones terminadas.
RETENTION_CHOICES = (7, 15, 30, 90)
DEFAULT_RETENTION = 30
_SUFFIX_ALPHABET = string.ascii_lowercase + string.digits


def base_slug(name: str) -> str:
    """«Operaciones Norte, S.A.» → `operaciones-norte-s-a`. Solo ASCII, para URLs limpias."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return slug[:SLUG_MAX].strip("-") or "espacio"


def slug_with_suffix(name: str) -> str:
    """Para cuando el slug base ya existe."""
    suffix = "".join(secrets.choice(_SUFFIX_ALPHABET) for _ in range(4))
    return f"{base_slug(name)[: SLUG_MAX - 5]}-{suffix}"


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    id: UUID
    name: str
    slug: str
    retention_days: int = DEFAULT_RETENTION


@dataclass(frozen=True, slots=True)
class Access:
    """Quién entra a qué espacio y con qué rol."""

    workspace: WorkspaceInfo
    user_id: UUID
    role: Role

    def can(self, action: Action) -> bool:
        return can(self.role, action)


@dataclass(frozen=True, slots=True)
class MemberInfo:
    user_id: UUID
    email: str
    full_name: str
    role: Role
    joined_at: datetime


@dataclass(frozen=True, slots=True)
class InvitationInfo:
    id: UUID
    email: str
    role: Role
    expires_at: datetime
    workspace: WorkspaceInfo


@dataclass(frozen=True, slots=True)
class TokenInfo:
    id: UUID
    name: str
    prefix: str
    scopes: tuple[Action, ...]
    created_by: UUID
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None


class Actions:
    """Acciones de la bitácora que registra este módulo."""

    WORKSPACE_CREATED = "workspace.created"
    WORKSPACE_RENAMED = "workspace.renamed"
    RETENTION_CHANGED = "workspace.retention_changed"
    WORKSPACE_DELETED = "workspace.deleted"
    MEMBER_ROLE_CHANGED = "member.role_changed"
    MEMBER_REMOVED = "member.removed"
    INVITATION_SENT = "invitation.sent"
    INVITATION_REVOKED = "invitation.revoked"
    INVITATION_ACCEPTED = "invitation.accepted"
    API_TOKEN_CREATED = "api_token.created"  # noqa: S105
    API_TOKEN_REVOKED = "api_token.revoked"  # noqa: S105
