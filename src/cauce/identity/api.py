"""Única entrada pública del módulo `identity` para los demás módulos."""

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from uuid import UUID

from cauce.identity.application import registration
from cauce.identity.domain.accounts import Account
from cauce.identity.infrastructure.gateways import (
    count_stale_second_factors,
    count_unreadable_second_factors,
    delete_guest,
    expired_guests,
    purge_mail_codes,
    purge_sessions,
    reseal_second_factors,
)
from cauce.identity.interface import deps
from cauce.identity.interface.session import allow_turnstile, is_human, start_session


def find_account(email: str) -> Account | None:
    """Cuenta activa con ese correo (sin distinguir mayúsculas), o None."""
    return deps.accounts.find_active_by_email(email)


def get_account(user_id: UUID) -> Account | None:
    return deps.accounts.get_active(user_id)


def accounts_by_id(user_ids: Iterable[UUID]) -> dict[UUID, Account]:
    """Cuentas por id, activas o no; sirve para mostrar nombres en listas y en la bitácora."""
    return deps.accounts.names(user_ids)


def create_guest(
    *, ip: str, now: datetime, lifetime: timedelta, is_human: Callable[[], bool]
) -> Account:
    """Cuenta de la demostración: sin contraseña y con fecha de borrado."""
    return registration.register_guest(
        ip=ip, now=now, lifetime=lifetime, accounts=deps.accounts, is_human=is_human
    )


__all__ = [
    "Account",
    "accounts_by_id",
    "allow_turnstile",
    "count_stale_second_factors",
    "count_unreadable_second_factors",
    "create_guest",
    "delete_guest",
    "expired_guests",
    "find_account",
    "get_account",
    "is_human",
    "purge_mail_codes",
    "purge_sessions",
    "reseal_second_factors",
    "start_session",
]
