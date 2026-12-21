"""Cambio de contraseña con la sesión iniciada."""

from cauce.audit.api import record_event
from cauce.identity.application.ports import Accounts
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import InvalidCredentialsError


def change_password(
    account: Account, current: str, new: str, *, ip: str, accounts: Accounts
) -> None:
    """`new` ya viene validada por los validadores de Django (formulario)."""
    if accounts.check_password(account.email, current) is None:
        raise InvalidCredentialsError("La contraseña actual no es correcta.")
    accounts.set_password(account.id, new)
    record_event(
        Actions.PASSWORD_CHANGED,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        ip=ip or None,
    )
