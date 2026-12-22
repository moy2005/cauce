"""Recuperar la contraseña y verificar el correo, con enlaces de un solo propósito."""

from datetime import datetime

from cauce.audit.api import count_events, record_event
from cauce.identity.application import authentication
from cauce.identity.application.authentication import SignInResult
from cauce.identity.application.ports import Accounts, Mailer, MailTokens
from cauce.identity.domain import throttling
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import InvalidLinkError, TooManyAttemptsError
from cauce.identity.domain.tokens import email_key


def _too_many(action: str, key: str, ip: str, now: datetime) -> bool:
    since = now - throttling.MAIL_WINDOW
    if count_events(action, since=since, target_type="email", target_id=key) >= (
        throttling.MAX_MAILS_PER_ACCOUNT
    ):
        return True
    return bool(ip) and count_events(action, since=since, ip=ip) >= throttling.MAX_MAILS_PER_IP


def request_reset(
    email: str,
    *,
    ip: str,
    now: datetime,
    accounts: Accounts,
    tokens: MailTokens,
    mailer: Mailer,
) -> None:
    """Responde igual exista o no la cuenta. El límite también cuenta los correos que no
    existen; si no, avisar solo a veces de «demasiados intentos» los delataría."""
    key = email_key(email)
    if _too_many(Actions.PASSWORD_RESET_REQUESTED, key, ip, now):
        raise TooManyAttemptsError
    account = accounts.find_active_by_email(email)
    record_event(
        Actions.PASSWORD_RESET_REQUESTED, target_type="email", target_id=key, ip=ip or None
    )
    if account is not None and not account.is_guest:
        mailer.send_reset(account, tokens.for_reset(account.id))


def reset_account(token: str, *, tokens: MailTokens) -> Account:
    account = tokens.reset_account(token)
    if account is None:
        raise InvalidLinkError
    return account


def reset_password(
    token: str,
    new: str,
    *,
    ip: str,
    now: datetime,
    accounts: Accounts,
    tokens: MailTokens,
    mailer: Mailer,
) -> SignInResult:
    """`new` ya viene validada. Cambiarla cierra las demás sesiones y gasta el enlace; el
    segundo factor se sigue pidiendo. Quien recibió el enlace demostró que el correo es suyo."""
    account = reset_account(token, tokens=tokens)
    accounts.set_password(account.id, new)
    accounts.mark_email_verified(account.id, account.email, now)
    record_event(
        Actions.PASSWORD_RESET,
        actor_id=account.id,
        target_type="user",
        target_id=str(account.id),
        ip=ip or None,
    )
    mailer.send_password_changed(account)
    return authentication.password_accepted(
        account, ip=ip, now=now, accounts=accounts, method="password_reset"
    )


def request_verification(
    account: Account, *, ip: str, now: datetime, tokens: MailTokens, mailer: Mailer
) -> None:
    if account.email_verified or account.is_guest:
        return
    key = email_key(account.email)
    if _too_many(Actions.VERIFICATION_REQUESTED, key, ip, now):
        raise TooManyAttemptsError
    record_event(
        Actions.VERIFICATION_REQUESTED,
        actor_id=account.id,
        target_type="email",
        target_id=key,
        ip=ip or None,
    )
    mailer.send_verification(account, tokens.for_verification(account))


def verify_email(
    token: str, *, ip: str, now: datetime, accounts: Accounts, tokens: MailTokens
) -> None:
    """No hace falta tener la sesión abierta: el enlace suele abrirse en el teléfono."""
    found = tokens.read_verification(token)
    if found is None:
        raise InvalidLinkError
    user_id, email = found
    account = accounts.get_active(user_id)
    if account is None or account.email != email:
        raise InvalidLinkError
    if accounts.mark_email_verified(user_id, email, now):
        record_event(
            Actions.EMAIL_VERIFIED,
            actor_id=user_id,
            target_type="user",
            target_id=str(user_id),
            ip=ip or None,
        )
