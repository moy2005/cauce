"""Recuperar la contraseña y verificar el correo.

Cada correo lleva un código para escribir en la página que lo pidió y un botón con un enlace
firmado, que sirve también desde otro aparato.
"""

from datetime import datetime
from uuid import UUID

from cauce.audit.api import count_events, record_event
from cauce.identity.application import authentication
from cauce.identity.application.authentication import SignInResult
from cauce.identity.application.ports import Accounts, MailCodes, Mailer, MailTokens
from cauce.identity.domain import codes as mail_codes
from cauce.identity.domain import throttling
from cauce.identity.domain.accounts import Account, Actions
from cauce.identity.domain.errors import (
    CodesBlockedError,
    InvalidLinkError,
    SpentCodeError,
    TooManyAttemptsError,
    WrongCodeError,
)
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
    codes: MailCodes,
    mailer: Mailer,
) -> UUID:
    """Responde igual exista o no la cuenta: también da un código que nadie recibe. El límite
    cuenta los correos que no existen; si no, avisar solo a veces los delataría."""
    key = email_key(email)
    if _too_many(Actions.PASSWORD_RESET_REQUESTED, key, ip, now):
        raise TooManyAttemptsError
    account = accounts.find_active_by_email(email)
    record_event(
        Actions.PASSWORD_RESET_REQUESTED, target_type="email", target_id=key, ip=ip or None
    )
    owner = account if account is not None and not account.is_guest else None
    code = mail_codes.new_code()
    code_id = codes.create(
        mail_codes.RESET, key, owner.id if owner else None, code, now + mail_codes.LIFETIME
    )
    if owner:
        mailer.send_reset(owner, tokens.for_reset(owner.id), code)
    return code_id


def _use_code(
    code_id: UUID, purpose: str, text: str, *, ip: str, now: datetime, key: str, codes: MailCodes
) -> UUID:
    since = now - mail_codes.FAILURE_WINDOW
    failures = count_events(
        Actions.MAIL_CODE_FAILED, since=since, target_type="email", target_id=key
    )
    if failures >= mail_codes.MAX_FAILURES_PER_EMAIL:
        raise CodesBlockedError
    code = mail_codes.clean_code(text)
    if not code:
        raise WrongCodeError("Escribe los 6 dígitos del código.")
    used = codes.use(code_id, purpose, code, now)
    if used.user_id is not None:
        return used.user_id
    if used.tries_left is None:
        raise SpentCodeError
    record_event(Actions.MAIL_CODE_FAILED, target_type="email", target_id=key, ip=ip or None)
    if used.tries_left == 0:
        raise SpentCodeError
    left = used.tries_left
    raise WrongCodeError(
        f"Ese código no es correcto. Te {'queda' if left == 1 else 'quedan'} {left} "
        f"{'intento' if left == 1 else 'intentos'}."
    )


def reset_token(
    code_id: UUID,
    email: str,
    text: str,
    *,
    ip: str,
    now: datetime,
    tokens: MailTokens,
    codes: MailCodes,
) -> str:
    """El código correcto vale lo mismo que abrir el enlace del correo."""
    key = email_key(email)
    user_id = _use_code(code_id, mail_codes.RESET, text, ip=ip, now=now, key=key, codes=codes)
    return tokens.for_reset(user_id)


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
    account: Account,
    *,
    ip: str,
    now: datetime,
    tokens: MailTokens,
    codes: MailCodes,
    mailer: Mailer,
) -> UUID | None:
    if account.email_verified or account.is_guest:
        return None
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
    code = mail_codes.new_code()
    code_id = codes.create(mail_codes.VERIFY, key, account.id, code, now + mail_codes.LIFETIME)
    mailer.send_verification(account, tokens.for_verification(account), code)
    return code_id


def verify_code(
    code_id: UUID,
    email: str,
    text: str,
    *,
    ip: str,
    now: datetime,
    accounts: Accounts,
    codes: MailCodes,
) -> None:
    key = email_key(email)
    user_id = _use_code(code_id, mail_codes.VERIFY, text, ip=ip, now=now, key=key, codes=codes)
    _mark_verified(user_id, email, ip=ip, now=now, accounts=accounts)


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
    _mark_verified(user_id, email, ip=ip, now=now, accounts=accounts)


def _mark_verified(
    user_id: UUID, email: str, *, ip: str, now: datetime, accounts: Accounts
) -> None:
    if accounts.mark_email_verified(user_id, email, now):
        record_event(
            Actions.EMAIL_VERIFIED,
            actor_id=user_id,
            target_type="user",
            target_id=str(user_id),
            ip=ip or None,
        )
