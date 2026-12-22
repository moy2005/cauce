"""Alta de cuenta con límite por dirección IP."""

import secrets
from collections.abc import Callable
from datetime import datetime, timedelta

from cauce.audit.api import count_events, record_event
from cauce.identity.application.ports import Accounts
from cauce.identity.domain import throttling
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import (
    AccountExistsError,
    NotHumanError,
    TooManyAttemptsError,
)


def _admit(ip: str, now: datetime, is_human: Callable[[], bool]) -> None:
    if ip and (
        count_events(Actions.ACCOUNT_CREATED, since=now - throttling.SIGNUP_WINDOW, ip=ip)
        >= throttling.MAX_SIGNUPS_PER_IP
    ):
        raise TooManyAttemptsError
    # Antes de decir si el correo existe: un programa no puede usar el registro para averiguarlo.
    if not is_human():
        raise NotHumanError


def _record(account: Account, ip: str, **metadata: object) -> None:
    record_event(
        Actions.ACCOUNT_CREATED,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        metadata=metadata,
        ip=ip or None,
    )


def register(
    email: str,
    full_name: str,
    password: str,
    *,
    ip: str,
    now: datetime,
    accounts: Accounts,
    is_human: Callable[[], bool],
) -> Account:
    """La contraseña ya viene validada por los validadores de Django (formulario)."""
    _admit(ip, now, is_human)
    if accounts.exists(email):
        raise AccountExistsError
    account = accounts.create(email, full_name, password)
    _record(account, ip)
    return account


def register_guest(
    *,
    ip: str,
    now: datetime,
    lifetime: timedelta,
    accounts: Accounts,
    is_human: Callable[[], bool],
) -> Account:
    """Cuenta sin contraseña para la demostración. Comparte el límite de altas por IP."""
    _admit(ip, now, is_human)
    # `.invalid` está reservado: ese correo no puede existir (RFC 2606).
    email = f"invitado-{secrets.token_hex(6)}@demo.invalid"
    account = accounts.create_guest(email, "Persona invitada", now + lifetime)
    _record(account, ip, guest=True)
    return account
