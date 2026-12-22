"""Enlaces firmados y correos de la cuenta."""

from uuid import UUID

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.urls import reverse

from cauce.identity.domain.accounts import Account
from cauce.identity.infrastructure.gateways import to_account
from cauce.identity.infrastructure.models import User
from cauce.shared.infrastructure import mail

VERIFICATION_MAX_AGE = 3 * 24 * 60 * 60


def _signer() -> signing.TimestampSigner:
    return signing.TimestampSigner(salt="cauce.identity.verificar", sep=".")


class SignedMailTokens:
    """Nada que guardar: el enlace lleva su firma y su fecha. El de contraseña incluye la
    contraseña anterior y la última entrada, así que deja de servir al usarse."""

    def for_reset(self, user_id: UUID) -> str:
        user = User.objects.get(id=user_id)
        return f"{user_id.hex}-{default_token_generator.make_token(user)}"

    def reset_account(self, token: str) -> Account | None:
        user_hex, _, signature = token.partition("-")
        try:
            user_id = UUID(hex=user_hex)
        except ValueError:
            return None
        user = User.objects.filter(id=user_id, is_active=True, expires_at__isnull=True).first()
        if user is None or not default_token_generator.check_token(user, signature):
            return None
        return to_account(user)

    def for_verification(self, account: Account) -> str:
        return _signer().sign_object([account.id.hex, account.email])

    def read_verification(self, token: str) -> tuple[UUID, str] | None:
        try:
            user_hex, email = _signer().unsign_object(token, max_age=VERIFICATION_MAX_AGE)
            return UUID(hex=user_hex), email
        except (signing.BadSignature, ValueError):
            return None


def _link(name: str, token: str) -> str:
    # `SITE_URL` y no la dirección de la petición: nadie debe poder elegir a dónde apunta.
    return settings.SITE_URL.rstrip("/") + reverse(f"identity:{name}", kwargs={"token": token})


class AccountMailer:
    def _post(self, account: Account, subject: str, template: str, url: str) -> None:
        context = {"name": account.full_name, "url": url}
        mail.post(account.email, subject, f"identity/email/{template}.txt", context)

    def send_reset(self, account: Account, token: str) -> None:
        url = _link("reset_password", token)
        self._post(account, "Cambia tu contraseña de Cauce", "reset", url)

    def send_password_changed(self, account: Account) -> None:
        url = settings.SITE_URL.rstrip("/") + reverse("identity:forgot_password")
        self._post(account, "Cambiaste tu contraseña de Cauce", "password_changed", url)

    def send_verification(self, account: Account, token: str) -> None:
        url = _link("verify_email", token)
        self._post(account, "Confirma tu correo en Cauce", "verify", url)
