"""Alta de cuenta con límite por dirección IP."""

from datetime import datetime

from cauce.audit.api import count_events, record_event
from cauce.identity.application.ports import Accounts
from cauce.identity.domain import throttling
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import AccountExistsError, TooManyAttemptsError


def register(
    email: str, full_name: str, password: str, *, ip: str, now: datetime, accounts: Accounts
) -> Account:
    """La contraseña ya viene validada por los validadores de Django (formulario)."""
    if ip and (
        count_events(Actions.ACCOUNT_CREATED, since=now - throttling.SIGNUP_WINDOW, ip=ip)
        >= throttling.MAX_SIGNUPS_PER_IP
    ):
        raise TooManyAttemptsError
    if accounts.exists(email):
        raise AccountExistsError
    account = accounts.create(email, full_name, password)
    record_event(
        Actions.ACCOUNT_CREATED,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        ip=ip or None,
    )
    return account
