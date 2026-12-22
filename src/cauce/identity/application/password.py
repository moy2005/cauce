"""Comprobar y cambiar la contraseña con la sesión iniciada."""

from datetime import datetime

from cauce.audit.api import count_events, record_event
from cauce.identity.application.ports import Accounts
from cauce.identity.domain import throttling
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import InvalidCredentialsError, TooManyAttemptsError


def require_password(
    account: Account, password: str, *, ip: str, now: datetime, accounts: Accounts
) -> None:
    """Las acciones que bajan la seguridad piden la contraseña otra vez, con límite de
    intentos: quien robe una sesión no puede adivinarla por aquí."""
    failures = count_events(
        Actions.PASSWORD_CHECK_FAILED,
        since=now - throttling.WINDOW,
        target_type="user",
        target_id=str(account.id),
    )
    if failures >= throttling.MAX_PASSWORD_CHECK_FAILURES:
        raise TooManyAttemptsError
    if accounts.check_password(account.email, password) is None:
        record_event(
            Actions.PASSWORD_CHECK_FAILED,
            actor_id=account.id,
            target_type="user",
            target_id=str(account.id),
            ip=ip or None,
        )
        raise InvalidCredentialsError("La contraseña actual no es correcta.")


def change_password(
    account: Account, current: str, new: str, *, ip: str, now: datetime, accounts: Accounts
) -> None:
    """`new` ya viene validada por los validadores de Django (formulario)."""
    require_password(account, current, ip=ip, now=now, accounts=accounts)
    accounts.set_password(account.id, new)
    record_event(
        Actions.PASSWORD_CHANGED,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        ip=ip or None,
    )
