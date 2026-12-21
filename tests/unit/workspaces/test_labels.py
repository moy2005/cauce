import pytest

from cauce.workspaces.domain.policy import Action
from cauce.workspaces.interface.labels import ACTION_LABELS, describe


def test_every_action_has_a_label() -> None:
    assert set(ACTION_LABELS) == set(Action)


@pytest.mark.parametrize(
    ("action", "metadata", "text"),
    [
        ("workspace.created", {"name": "Norte"}, "creó el espacio «Norte»"),
        ("workspace.renamed", {"before": "A", "after": "B"}, "renombró el espacio de «A» a «B»"),
        ("workspace.deleted", {}, "borró el espacio"),
        (
            "member.role_changed",
            {"email": "a@b.mx", "before": "owner", "after": "rol-desconocido"},
            "cambió el rol de a@b.mx de Propietario a rol-desconocido",
        ),
        ("member.removed", {"email": "a@b.mx"}, "quitó a a@b.mx del espacio"),
        ("member.removed", {"email": "a@b.mx", "left": True}, "salió del espacio"),
        ("invitation.sent", {"email": "a@b.mx", "role": "viewer"}, "invitó a a@b.mx como Lector"),
        ("invitation.revoked", {"email": "a@b.mx"}, "revocó la invitación de a@b.mx"),
        ("invitation.accepted", {"role": "operator"}, "aceptó la invitación como Operador"),
        (
            "api_token.created",
            {"name": "ERP", "prefix": "ab12cd34"},
            "creó el token «ERP» (cau_ab12cd34_…)",
        ),
        (
            "api_token.revoked",
            {"name": "ERP", "prefix": "ab12cd34"},
            "revocó el token «ERP» (cau_ab12cd34_…)",
        ),
        ("algo.nuevo", {}, "algo.nuevo"),
    ],
)
def test_describe(action: str, metadata: dict[str, object], text: str) -> None:
    assert describe(action, metadata) == text
