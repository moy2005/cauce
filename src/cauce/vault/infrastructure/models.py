from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cauce.shared.api import uuid7
from cauce.vault.domain.providers import PROVIDERS
from cauce.workspaces.api import TenantQuerySet


class Credential(models.Model):
    """Secreto cifrado de un espacio. El valor nunca sale de aquí sin `reveal`."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="credentials"
    )
    name = models.CharField(max_length=100)
    provider = models.CharField(
        max_length=32, choices=[(key, p.label) for key, p in PROVIDERS.items()]
    )
    # Fernet: incluye versión, fecha, IV y HMAC. El contexto `credential:<id>` va dentro.
    ciphertext = models.BinaryField()
    key_id = models.CharField(max_length=8, help_text="Huella de la llave con que se cifró.")
    hint = models.CharField(max_length=4, blank=True, help_text="Últimos 4 caracteres.")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    replaced_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet["Credential"].as_manager()

    class Meta:
        db_table = "credential"
        verbose_name = "credencial"
        verbose_name_plural = "credenciales"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "workspace", Lower("name"), name="credential_unique_name_per_workspace"
            ),
            models.CheckConstraint(
                condition=models.Q(provider__in=list(PROVIDERS)),
                name="credential_provider_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(key_id__regex=r"^[0-9a-f]{8}$"),
                name="credential_key_id_format",
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=r"\S"), name="credential_name_not_blank"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["key_id"], name="credential_key_id_idx"),
        ]

    def __str__(self) -> str:
        return self.name
