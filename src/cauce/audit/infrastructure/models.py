from typing import ClassVar

from django.db import models
from django.utils import timezone

from cauce.shared.domain.ids import uuid7


class AuditEvent(models.Model):
    """Bitácora de solo inserción: un trigger de PostgreSQL rechaza UPDATE y DELETE.

    `workspace_id` y `actor_id` no son llaves foráneas a propósito: la bitácora debe
    sobrevivir al borrado del espacio o de la persona (no repudio).
    """

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace_id = models.UUIDField(null=True, blank=True)
    actor_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=64)
    target_type = models.CharField(max_length=32, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "audit_event"
        verbose_name = "evento de bitácora"
        verbose_name_plural = "eventos de bitácora"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["workspace_id", "-id"], name="audit_workspace_idx"),
            models.Index(
                fields=["action", "target_type", "target_id", "at"], name="audit_target_idx"
            ),
            models.Index(fields=["action", "ip", "at"], name="audit_ip_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.target_type}:{self.target_id}"
