"""Implementación con el ORM de los puertos de `application.ports`."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from django.contrib.auth import authenticate
from django.db import transaction

from cauce.identity.domain.accounts import Account
from cauce.identity.infrastructure.models import BackupCode, TotpDevice, User, normalize_email


def to_account(user: User) -> Account:
    return Account(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        has_second_factor=TotpDevice.objects.filter(
            user_id=user.id, confirmed_at__isnull=False
        ).exists(),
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
        TotpDevice.objects.update_or_create(
            user_id=user_id, defaults={"secret": secret, "confirmed_at": None}
        )

    def pending_secret(self, user_id: UUID) -> str | None:
        device = TotpDevice.objects.filter(user_id=user_id, confirmed_at__isnull=True).first()
        return device.secret if device else None

    @transaction.atomic
    def confirm(self, user_id: UUID, step: int, code_hashes: list[str], when: datetime) -> None:
        TotpDevice.objects.filter(user_id=user_id).update(confirmed_at=when, last_used_step=step)
        self.replace_backup_codes(user_id, code_hashes)

    def secret_and_last_step(self, user_id: UUID) -> tuple[str, int | None] | None:
        device = TotpDevice.objects.filter(user_id=user_id, confirmed_at__isnull=False).first()
        return (device.secret, device.last_used_step) if device else None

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
