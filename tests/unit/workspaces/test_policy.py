"""Matriz rol por acción: la tabla esperada se escribe a mano, aparte de la política.

Si alguien cambia un permiso en `policy.py`, esta prueba falla hasta que se actualice aquí
también: un cambio de permisos nunca pasa sin que alguien lo revise.
"""

import itertools

import pytest

from cauce.workspaces.domain.policy import PERMISSIONS, TOKEN_SCOPES, Action, Role, can

OWN, EDI, OPE, VIE = Role.OWNER, Role.EDITOR, Role.OPERATOR, Role.VIEWER
EXPECTED: dict[Action, set[Role]] = {
    Action.WORKSPACE_VIEW: {OWN, EDI, OPE, VIE},
    Action.WORKSPACE_RENAME: {OWN},
    Action.WORKSPACE_DELETE: {OWN},
    Action.MEMBERS_VIEW: {OWN, EDI, OPE, VIE},
    Action.MEMBERS_MANAGE: {OWN},
    Action.WORKFLOWS_VIEW: {OWN, EDI, OPE, VIE},
    Action.WORKFLOWS_EDIT: {OWN, EDI},
    Action.WORKFLOWS_PAUSE: {OWN, EDI, OPE},
    Action.TRIGGERS_EDIT: {OWN, EDI},
    Action.RUNS_VIEW: {OWN, EDI, OPE, VIE},
    Action.RUNS_EXECUTE: {OWN, EDI, OPE},
    Action.RUNS_RETRY: {OWN, EDI, OPE},
    Action.RUNS_CANCEL: {OWN, EDI, OPE},
    Action.CREDENTIALS_VIEW: {OWN, EDI},
    Action.CREDENTIALS_EDIT: {OWN, EDI},
    Action.CREDENTIALS_ROTATE_KEYS: {OWN},
    Action.TABLES_VIEW: {OWN, EDI, OPE, VIE},
    Action.TABLES_EDIT: {OWN, EDI},
    Action.TOKENS_MANAGE: {OWN},
    Action.AUDIT_VIEW: {OWN},
}


def test_matrix_lists_every_action() -> None:
    assert set(EXPECTED) == set(Action)


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("action", list(Action))
def test_role_action_matrix(role: Role, action: Action) -> None:
    assert can(role, action) is (role in EXPECTED[action])


@pytest.mark.parametrize("action", list(Action))
def test_without_membership_nothing_is_allowed(action: Action) -> None:
    assert can(None, action) is False


def test_roles_are_cumulative() -> None:
    order = [Role.VIEWER, Role.OPERATOR, Role.EDITOR, Role.OWNER]
    for lower, higher in itertools.pairwise(order):
        assert PERMISSIONS[lower] < PERMISSIONS[higher]


def test_tokens_cannot_administer_the_workspace() -> None:
    forbidden = {
        Action.WORKSPACE_RENAME,
        Action.WORKSPACE_DELETE,
        Action.MEMBERS_MANAGE,
        Action.TOKENS_MANAGE,
        Action.CREDENTIALS_ROTATE_KEYS,
    }
    assert forbidden.isdisjoint(TOKEN_SCOPES)


def test_actions_compare_as_plain_strings() -> None:
    """La navegación (en `shared`) pregunta con texto, sin importar `Action`."""
    assert can(Role.OWNER, "audit.view")  # type: ignore[arg-type]
