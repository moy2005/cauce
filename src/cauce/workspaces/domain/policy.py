"""Política de acceso: qué puede hacer cada rol dentro de un espacio de trabajo.

Es la única fuente de verdad de permisos (patrón Specification): la usan las vistas, la
API y los tokens. Los roles son acumulativos: cada uno puede todo lo del anterior.
"""

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    OPERATOR = "operator"
    VIEWER = "viewer"

    @property
    def label(self) -> str:
        return ROLE_LABELS[self]


ROLE_LABELS = {
    Role.OWNER: "Propietario",
    Role.EDITOR: "Editor",
    Role.OPERATOR: "Operador",
    Role.VIEWER: "Lector",
}


class Action(StrEnum):
    WORKSPACE_VIEW = "workspace.view"
    WORKSPACE_RENAME = "workspace.rename"
    WORKSPACE_DELETE = "workspace.delete"
    MEMBERS_VIEW = "members.view"
    MEMBERS_MANAGE = "members.manage"
    WORKFLOWS_VIEW = "workflows.view"
    WORKFLOWS_EDIT = "workflows.edit"
    WORKFLOWS_PAUSE = "workflows.pause"
    TRIGGERS_EDIT = "triggers.edit"
    RUNS_VIEW = "runs.view"
    RUNS_EXECUTE = "runs.execute"
    RUNS_RETRY = "runs.retry"
    RUNS_CANCEL = "runs.cancel"
    CREDENTIALS_VIEW = "credentials.view"
    CREDENTIALS_EDIT = "credentials.edit"
    CREDENTIALS_ROTATE_KEYS = "credentials.rotate_keys"
    TABLES_VIEW = "tables.view"
    TABLES_EDIT = "tables.edit"
    TOKENS_MANAGE = "tokens.manage"
    AUDIT_VIEW = "audit.view"


_VIEWER = frozenset(
    {
        Action.WORKSPACE_VIEW,
        Action.MEMBERS_VIEW,
        Action.WORKFLOWS_VIEW,
        Action.RUNS_VIEW,
        Action.TABLES_VIEW,
    }
)
_OPERATOR = _VIEWER | {
    Action.WORKFLOWS_PAUSE,
    Action.RUNS_EXECUTE,
    Action.RUNS_RETRY,
    Action.RUNS_CANCEL,
}
_EDITOR = _OPERATOR | {
    Action.WORKFLOWS_EDIT,
    Action.TRIGGERS_EDIT,
    Action.CREDENTIALS_VIEW,
    Action.CREDENTIALS_EDIT,
    Action.TABLES_EDIT,
}
_OWNER = frozenset(Action)

PERMISSIONS: dict[Role, frozenset[Action]] = {
    Role.VIEWER: _VIEWER,
    Role.OPERATOR: _OPERATOR,
    Role.EDITOR: _EDITOR,
    Role.OWNER: _OWNER,
}

# Lo que un token de API puede pedir. Administrar el espacio queda fuera a propósito:
# eso solo se hace con sesión (y, si se quiere, con verificación en dos pasos).
TOKEN_SCOPES: tuple[Action, ...] = (
    Action.WORKFLOWS_VIEW,
    Action.WORKFLOWS_EDIT,
    Action.TRIGGERS_EDIT,
    Action.RUNS_VIEW,
    Action.RUNS_EXECUTE,
    Action.RUNS_RETRY,
    Action.RUNS_CANCEL,
    Action.TABLES_VIEW,
    Action.TABLES_EDIT,
    Action.MEMBERS_VIEW,
    Action.AUDIT_VIEW,
    Action.CREDENTIALS_VIEW,
    Action.CREDENTIALS_EDIT,
)


def can(role: Role | None, action: Action) -> bool:
    """`None` es alguien sin membresía: no puede nada."""
    return role is not None and action in PERMISSIONS[role]
