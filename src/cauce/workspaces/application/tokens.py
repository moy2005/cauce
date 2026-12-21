"""Tokens de API: crear, revocar y autenticar.

Un token actúa con sus alcances, pero nunca más allá del rol actual de quien lo creó: si a
esa persona le bajan el rol o la quitan del espacio, el token pierde esos permisos.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from cauce.audit.api import record_event
from cauce.shared.domain.errors import NotFoundError
from cauce.workspaces.application.access import authorize
from cauce.workspaces.application.ports import WorkspaceStore
from cauce.workspaces.domain.errors import InvalidScopesError
from cauce.workspaces.domain.policy import TOKEN_SCOPES, Action, Role
from cauce.workspaces.domain.secrets import looks_like_api_token, new_api_token, sha256
from cauce.workspaces.domain.workspaces import Access, Actions, TokenInfo

LIFETIME_DAYS = (30, 90, 365)


@dataclass(frozen=True, slots=True)
class TokenAccess:
    token: TokenInfo
    access: Access

    def allows(self, action: Action) -> bool:
        return action in self.token.scopes and self.access.can(action)


def list_tokens(access: Access, *, now: datetime, store: WorkspaceStore) -> list[TokenInfo]:
    authorize(access, Action.TOKENS_MANAGE)
    return store.tokens(access.workspace.id, now)


def create_token(
    access: Access,
    name: str,
    scopes: list[Action],
    days: int,
    *,
    ip: str,
    now: datetime,
    store: WorkspaceStore,
) -> tuple[str, TokenInfo]:
    """Devuelve el token completo, que solo se muestra esta vez."""
    authorize(access, Action.TOKENS_MANAGE)
    chosen = sorted(set(scopes))
    if not chosen or any(s not in TOKEN_SCOPES or not access.can(s) for s in chosen):
        raise InvalidScopesError
    if days not in LIFETIME_DAYS:
        raise InvalidScopesError("Elige una duración de la lista.")
    raw, prefix = new_api_token()
    token = store.create_token(
        access.workspace.id,
        name.strip(),
        prefix,
        sha256(raw),
        chosen,
        access.user_id,
        now,
        now + timedelta(days=days),
    )
    record_event(
        Actions.API_TOKEN_CREATED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="api_token",
        target_id=str(token.id),
        metadata={"name": token.name, "prefix": prefix, "scopes": [str(s) for s in chosen]},
        ip=ip or None,
    )
    return raw, token


def revoke_token(
    access: Access, token_id: UUID, *, ip: str, now: datetime, store: WorkspaceStore
) -> None:
    authorize(access, Action.TOKENS_MANAGE)
    token = store.revoke_token(access.workspace.id, token_id, now)
    if token is None:
        raise NotFoundError
    record_event(
        Actions.API_TOKEN_REVOKED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="api_token",
        target_id=str(token_id),
        metadata={"name": token.name, "prefix": token.prefix},
        ip=ip or None,
    )


def authenticate_token(raw: str, *, now: datetime, store: WorkspaceStore) -> TokenAccess | None:
    if not looks_like_api_token(raw):
        return None
    found = store.find_active_token(sha256(raw), now)
    if found is None:
        return None
    token, workspace = found
    role: Role | None = store.role_of(workspace.id, token.created_by)
    if role is None:
        return None
    store.touch_token(token.id, now)
    return TokenAccess(token=token, access=Access(workspace, token.created_by, role))
