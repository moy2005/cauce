from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cauce.shared.domain.ids import uuid7


def normalize_email(email: str) -> str:
    return email.strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def create_user(
        self, email: str, full_name: str, password: str | None = None, **extra: Any
    ) -> "User":
        if not email:
            raise ValueError("El correo es obligatorio.")
        user = self.model(email=normalize_email(email), full_name=full_name.strip(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(
        self, email: str, full_name: str, password: str | None = None, **extra: Any
    ) -> "User":
        extra.update(is_staff=True, is_superuser=True)
        return self.create_user(email, full_name, password, **extra)

    def get_by_natural_key(self, username: str | None) -> "User":
        return self.get(email=normalize_email(username or ""))


class User(AbstractBaseUser, PermissionsMixin):
    """Persona con cuenta. Los permisos de trabajo vienen de su rol en cada espacio."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    email = models.EmailField("correo", max_length=254, unique=True)
    full_name = models.CharField("nombre completo", max_length=150)
    is_active = models.BooleanField("activa", default=True)
    is_staff = models.BooleanField("acceso al admin de Django", default=False)
    date_joined = models.DateTimeField("alta", default=timezone.now)
    email_verified_at = models.DateTimeField("correo verificado", null=True, blank=True)
    # Solo en cuentas de la demostración: a esa hora se borran con sus espacios.
    expires_at = models.DateTimeField("vence", null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["full_name"]

    class Meta:
        db_table = "identity_user"
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                "expires_at",
                name="identity_user_expires_idx",
                condition=models.Q(expires_at__isnull=False),
            ),
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(Lower("email"), name="identity_user_email_ci_uniq"),
            models.CheckConstraint(
                condition=~models.Q(email=""), name="identity_user_email_not_empty"
            ),
        ]

    def __str__(self) -> str:
        return self.full_name


class TotpDevice(models.Model):
    """App de autenticación de una persona. Activa solo cuando `confirmed_at` tiene fecha."""

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, primary_key=True, related_name="totp_device"
    )
    # Secreto TOTP cifrado con `ENCRYPTION_KEYS` (contexto `totp:<user_id>`), fase 4.
    secret_ciphertext = models.BinaryField()
    key_id = models.CharField(max_length=8)
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # Último paso de 30 s aceptado: impide reutilizar un código.
    last_used_step = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "identity_totp_device"
        verbose_name = "app de autenticación"
        verbose_name_plural = "apps de autenticación"

    def __str__(self) -> str:
        return f"TOTP de {self.user_id}"


class MailCode(models.Model):
    """Código de seis dígitos enviado por correo. Dura minutos y se borra al usarse."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    purpose = models.CharField(max_length=10)
    # Huella del correo al que se pidió, como en la bitácora de intentos.
    email_key = models.CharField(max_length=40)
    # Vacío si no hay cuenta con ese correo: la página no debe delatarlo.
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, related_name="+")
    # HMAC con la llave del servicio: con seis dígitos, un hash simple se revierte al instante.
    code_hmac = models.CharField(max_length=64)
    tries = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "identity_mail_code"
        verbose_name = "código por correo"
        verbose_name_plural = "códigos por correo"

    def __str__(self) -> str:
        return f"Código por correo {self.id}"


class BackupCode(models.Model):
    """Código de respaldo de un solo uso; solo se guarda su hash."""

    pk = models.CompositePrimaryKey("user_id", "code_sha256")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="backup_codes")
    code_sha256 = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "identity_backup_code"
        verbose_name = "código de respaldo"
        verbose_name_plural = "códigos de respaldo"

    def __str__(self) -> str:
        return f"Código de respaldo de {self.user_id}"
