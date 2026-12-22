"""Inicio de sesión con límite de intentos y segundo factor opcional."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cauce.audit.api import count_events, record_event
from cauce.identity.application.ports import Accounts, SecondFactors
from cauce.identity.domain import throttling, totp
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import (
    InvalidCredentialsError,
    InvalidSecondFactorError,
    TooManyAttemptsError,
)
from cauce.identity.domain.tokens import email_key, hash_secret, normalize_backup_code


@dataclass(frozen=True, slots=True)
class SignInResult:
    account: Account
    needs_second_factor: bool


def sign_in(
    email: str, password: str, *, ip: str, now: datetime, accounts: Accounts
) -> SignInResult:
    key = email_key(email)
    since = now - throttling.WINDOW
    account_failures = count_events(
        Actions.LOGIN_FAILED, since=since, target_type="login", target_id=key
    )
    ip_failures = count_events(Actions.LOGIN_FAILED, since=since, ip=ip) if ip else 0
    if throttling.is_throttled(account_failures=account_failures, ip_failures=ip_failures):
        record_event(Actions.LOGIN_BLOCKED, target_type="login", target_id=key, ip=ip or None)
        raise TooManyAttemptsError

    account = accounts.check_password(email, password)
    if account is None:
        record_event(Actions.LOGIN_FAILED, target_type="login", target_id=key, ip=ip or None)
        raise InvalidCredentialsError

    return password_accepted(account, ip=ip, now=now, accounts=accounts, method="password")


def password_accepted(
    account: Account, *, ip: str, now: datetime, accounts: Accounts, method: str
) -> SignInResult:
    """La contraseña ya está comprobada (o recién cambiada): falta, si lo hay, el segundo factor."""
    if account.has_second_factor:
        record_event(Actions.PASSWORD_VERIFIED, actor_id=account.id, ip=ip or None)
        return SignInResult(account, needs_second_factor=True)

    _complete(account, ip=ip, now=now, accounts=accounts, method=method)
    return SignInResult(account, needs_second_factor=False)


def verify_second_factor(
    user_id: UUID,
    code: str,
    *,
    ip: str,
    now: datetime,
    accounts: Accounts,
    factors: SecondFactors,
) -> Account:
    account = accounts.get_active(user_id)
    if account is None or not account.has_second_factor:
        raise InvalidSecondFactorError
    failures = count_events(
        Actions.SECOND_FACTOR_FAILED,
        since=now - throttling.WINDOW,
        target_type="user",
        target_id=str(user_id),
    )
    if failures >= throttling.MAX_SECOND_FACTOR_FAILURES:
        raise TooManyAttemptsError

    method = _check_code(user_id, code, now=now, factors=factors)
    if method is None:
        record_event(
            Actions.SECOND_FACTOR_FAILED,
            actor_id=user_id,
            target_type="user",
            target_id=str(user_id),
            ip=ip or None,
        )
        raise InvalidSecondFactorError

    _complete(account, ip=ip, now=now, accounts=accounts, method=method)
    return account


def record_logout(user_id: UUID, *, ip: str) -> None:
    record_event(Actions.LOGOUT, actor_id=user_id, ip=ip or None)


def _check_code(user_id: UUID, code: str, *, now: datetime, factors: SecondFactors) -> str | None:
    device = factors.secret_and_last_step(user_id)
    if device is not None:
        secret, last_step = device
        step = totp.matching_step(secret, code, now.timestamp(), after_step=last_step)
        if step is not None and factors.accept_step(user_id, step):
            return "totp"
    backup = normalize_backup_code(code)
    if backup and factors.use_backup_code(user_id, hash_secret(backup), now):
        return "backup_code"
    return None


def _complete(account: Account, *, ip: str, now: datetime, accounts: Accounts, method: str) -> None:
    accounts.touch_last_login(account.id, now)
    record_event(
        Actions.LOGIN_SUCCEEDED,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        metadata={"method": method},
        ip=ip or None,
    )
