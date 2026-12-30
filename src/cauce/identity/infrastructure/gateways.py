"""Implementación con el ORM de los puertos de `application.ports`."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from django.contrib.auth import authenticate
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import F
from django.utils.crypto import constant_time_compare, salted_hmac

from cauce.identity.application.ports import CodeUse
from cauce.identity.domain.accounts import Account
from cauce.identity.domain.codes import MAX_TRIES
from cauce.identity.infrastructure.models import (
    BackupCode,
    MailCode,
    TotpDevice,
    User,
    normalize_email,
)
from cauce.shared.infrastructure.encryption import get_keyring


def _context(user_id: UUID) -> str:
    return f"totp:{user_id}"


def _secret(device: TotpDevice) -> str:
    return get_keyring().open(device.secret_ciphertext, _context(device.user_id)).decode()


def to_account(user: User) -> Account:
    return Account(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        has_second_factor=TotpDevice.objects.filter(
            user_id=user.id, confirmed_at__isnull=False
        ).exists(),
        email_verified=user.email_verified_at is not None,
        expires_at=user.expires_at,
    )


class DjangoAccounts:
    def check_password(self, email: str, password: str) -> Account | None:
        user = authenticate(username=normalize_email(email), password=password)
        return to_account(user) if isinstance(user, User) else None

    def get_active(self, user_id: UUID) -> Account | None:
        user = User.objects.filter(id=user_id, is_active=True).first()
        return to_account(user) if user else None

    def find_active_by_email(self, email: str) -> Account | None:
        user = User.objects.filter(email=normalize_email(email), is_active=True).first()
        return to_account(user) if user else None

    def exists(self, email: str) -> bool:
        return User.objects.filter(email=normalize_email(email)).exists()

    def create(self, email: str, full_name: str, password: str) -> Account:
        return to_account(User.objects.create_user(email, full_name, password))

    def create_guest(self, email: str, full_name: str, expires_at: datetime) -> Account:
        # Sin contraseña no se puede entrar: la única sesión es la que se abre al crearla.
        return to_account(User.objects.create_user(email, full_name, expires_at=expires_at))

    def mark_email_verified(self, user_id: UUID, email: str, when: datetime) -> bool:
        return bool(
            User.objects.filter(id=user_id, email=email, email_verified_at__isnull=True).update(
                email_verified_at=when
            )
        )

    def set_password(self, user_id: UUID, password: str) -> None:
        user = User.objects.get(id=user_id)
        user.set_password(password)
        user.save(update_fields=["password"])

    def touch_last_login(self, user_id: UUID, when: datetime) -> None:
        User.objects.filter(id=user_id).update(last_login=when)

    def names(self, user_ids: Iterable[UUID]) -> dict[UUID, Account]:
        users = User.objects.filter(id__in=set(user_ids))
        return {user.id: to_account(user) for user in users}


class DjangoSecondFactors:
    def start(self, user_id: UUID, secret: str) -> None:
        sealed = get_keyring().seal(secret.encode(), _context(user_id))
        TotpDevice.objects.update_or_create(
            user_id=user_id,
            defaults={
                "secret_ciphertext": sealed.ciphertext,
                "key_id": sealed.key_id,
                "confirmed_at": None,
            },
        )

    def pending_secret(self, user_id: UUID) -> str | None:
        device = TotpDevice.objects.filter(user_id=user_id, confirmed_at__isnull=True).first()
        return _secret(device) if device else None

    @transaction.atomic
    def confirm(self, user_id: UUID, step: int, code_hashes: list[str], when: datetime) -> None:
        TotpDevice.objects.filter(user_id=user_id).update(confirmed_at=when, last_used_step=step)
        self.replace_backup_codes(user_id, code_hashes)

    def secret_and_last_step(self, user_id: UUID) -> tuple[str, int | None] | None:
        device = TotpDevice.objects.filter(user_id=user_id, confirmed_at__isnull=False).first()
        return (_secret(device), device.last_used_step) if device else None

    def accept_step(self, user_id: UUID, step: int) -> bool:
        """Marca el paso como usado solo si es posterior al último (atómico ante carreras)."""
        updated = (
            TotpDevice.objects.filter(user_id=user_id, confirmed_at__isnull=False)
            .exclude(last_used_step__gte=step)
            .update(last_used_step=step)
        )
        return updated == 1

    def use_backup_code(self, user_id: UUID, code_hash: str, when: datetime) -> bool:
        updated = BackupCode.objects.filter(
            user_id=user_id, code_sha256=code_hash, used_at__isnull=True
        ).update(used_at=when)
        return updated == 1

    @transaction.atomic
    def replace_backup_codes(self, user_id: UUID, code_hashes: list[str]) -> None:
        BackupCode.objects.filter(user_id=user_id).delete()
        BackupCode.objects.bulk_create(
            BackupCode(user_id=user_id, code_sha256=code_hash) for code_hash in code_hashes
        )

    def remaining_backup_codes(self, user_id: UUID) -> int:
        return BackupCode.objects.filter(user_id=user_id, used_at__isnull=True).count()

    @transaction.atomic
    def remove(self, user_id: UUID) -> None:
        TotpDevice.objects.filter(user_id=user_id).delete()
        BackupCode.objects.filter(user_id=user_id).delete()


class DjangoMailCodes:
    @staticmethod
    def _hmac(code_id: UUID, code: str) -> str:
        return salted_hmac(f"cauce.identity.codigo:{code_id}", code, algorithm="sha256").hexdigest()

    def create(
        self, purpose: str, key: str, user_id: UUID | None, code: str, expires_at: datetime
    ) -> UUID:
        """No anula los anteriores: si no, cualquiera que sepa el correo dejaría inservible el
        código que su dueño está escribiendo."""
        row = MailCode(purpose=purpose, email_key=key, user_id=user_id, expires_at=expires_at)
        row.code_hmac = self._hmac(row.id, code)
        row.save(force_insert=True)
        return row.id

    def use(self, code_id: UUID, purpose: str, code: str, now: datetime) -> CodeUse:
        """Cuenta el intento antes de comparar: varias peticiones a la vez no ganan intentos."""
        alive = MailCode.objects.filter(id=code_id, purpose=purpose, expires_at__gt=now)
        if not alive.filter(tries__lt=MAX_TRIES).update(tries=F("tries") + 1):
            return CodeUse()
        row = MailCode.objects.filter(id=code_id).first()
        if row is None:  # lo usó otra petición en este instante
            return CodeUse()
        right = constant_time_compare(row.code_hmac, self._hmac(code_id, code))
        if right and row.user_id and MailCode.objects.filter(id=code_id).delete()[0]:
            return CodeUse(row.user_id, row.email_key)
        return CodeUse(None, row.email_key, max(MAX_TRIES - row.tries, 0))


def purge_mail_codes(now: datetime) -> int:
    old = MailCode.objects.filter(expires_at__lt=now).values_list("pk", flat=True)
    return MailCode.objects.filter(pk__in=list(old[:5000])).delete()[0]


def reseal_second_factors() -> int:
    """Recifra con la llave principal los secretos TOTP cifrados con una anterior."""
    keyring = get_keyring()
    done = 0
    stale = TotpDevice.objects.exclude(key_id=keyring.primary_id).only(
        "user_id", "secret_ciphertext", "key_id"
    )
    for device in stale.iterator(chunk_size=200):
        sealed = keyring.reseal(device.secret_ciphertext, _context(device.user_id))
        done += TotpDevice.objects.filter(user_id=device.user_id, key_id=device.key_id).update(
            secret_ciphertext=sealed.ciphertext, key_id=sealed.key_id
        )
    return done


def count_stale_second_factors() -> int:
    return TotpDevice.objects.exclude(key_id=get_keyring().primary_id).count()


def count_unreadable_second_factors() -> int:
    keyring = get_keyring()
    rows = TotpDevice.objects.values_list("user_id", "secret_ciphertext").iterator(chunk_size=200)
    return sum(not keyring.can_open(sealed, _context(user_id)) for user_id, sealed in rows)


def expired_guests(now: datetime, limit: int = 50) -> list[UUID]:
    expired = User.objects.filter(expires_at__lte=now).order_by("expires_at")
    return list(expired.values_list("id", flat=True)[:limit])


def delete_guest(user_id: UUID) -> None:
    User.objects.filter(id=user_id, expires_at__isnull=False).delete()


def purge_sessions(now: datetime) -> int:
    """Django no borra solo las sesiones vencidas. Por tandas, para no bloquear la tabla."""
    old = Session.objects.filter(expire_date__lt=now).values_list("pk", flat=True)
    return Session.objects.filter(pk__in=list(old[:5000])).delete()[0]
