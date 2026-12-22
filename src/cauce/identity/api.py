"""Única entrada pública del módulo `identity` para los demás módulos."""

from collections.abc import Iterable
from uuid import UUID

from cauce.identity.domain.accounts import Account
from cauce.identity.infrastructure.gateways import (
    count_stale_second_factors,
    count_unreadable_second_factors,
    purge_sessions,
    reseal_second_factors,
)
from cauce.identity.interface import deps


def find_account(email: str) -> Account | None:
    """Cuenta activa con ese correo (sin distinguir mayúsculas), o None."""
    return deps.accounts.find_active_by_email(email)


def get_account(user_id: UUID) -> Account | None:
    return deps.accounts.get_active(user_id)


def accounts_by_id(user_ids: Iterable[UUID]) -> dict[UUID, Account]:
    """Cuentas por id, activas o no; sirve para mostrar nombres en listas y en la bitácora."""
    return deps.accounts.names(user_ids)


__all__ = [
    "Account",
    "accounts_by_id",
    "count_stale_second_factors",
    "count_unreadable_second_factors",
    "find_account",
    "get_account",
    "purge_sessions",
    "reseal_second_factors",
]
