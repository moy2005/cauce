"""Disparadores (PLAN.md §4). Cada tipo tiene su tabla 1:1: sin columnas nulas por tipo."""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from cauce.shared.api import uuid7
from cauce.triggers.domain.triggers import Kind, Overlap, SignatureMode


class Trigger(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    # El espacio se deduce del flujo (3FN).
    workflow = models.ForeignKey(
        "workflows.Workflow", on_delete=models.CASCADE, related_name="triggers"
    )
    kind = models.CharField(max_length=10)
    name = models.CharField(max_length=100)
    enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "trigger"
        verbose_name = "disparador"
        verbose_name_plural = "disparadores"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=Q(kind__in=Kind.ALL), name="trigger_kind_valid"),
        ]

    def __str__(self) -> str:
        return self.name


class WebhookTrigger(models.Model):
    trigger = models.OneToOneField(
        Trigger, on_delete=models.CASCADE, primary_key=True, related_name="webhook"
    )
    public_id = models.CharField(max_length=40, unique=True)
    signature_mode = models.CharField(max_length=10, default=SignatureMode.STANDARD)
    secret_ciphertext = models.BinaryField()
    key_id = models.CharField(max_length=8)
    last_rejected_at = models.DateTimeField(null=True, blank=True)
    last_rejection = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "webhook_trigger"
        verbose_name = "webhook"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=Q(signature_mode__in=SignatureMode.ALL), name="webhook_mode_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.public_id


class CronTrigger(models.Model):
    trigger = models.OneToOneField(
        Trigger, on_delete=models.CASCADE, primary_key=True, related_name="cron"
    )
    expression = models.CharField(max_length=100)
    timezone = models.CharField(max_length=64)
    overlap = models.CharField(max_length=5, default=Overlap.SKIP)
    # Vacío mientras está desactivado, o si el horario ya no vuelve a ocurrir.
    next_fire_at = models.DateTimeField(null=True, blank=True)
    last_fired_at = models.DateTimeField(null=True, blank=True)
    last_skipped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "cron_trigger"
        verbose_name = "horario"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=Q(overlap__in=Overlap.ALL), name="cron_overlap_valid"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(
                fields=["next_fire_at"],
                condition=Q(next_fire_at__isnull=False),
                name="cron_trigger_due",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.expression} ({self.timezone})"


class InboundEvent(models.Model):
    """Un webhook aceptado. Su único fin es reconocer repetidos; el contenido queda en la
    entrada de la ejecución. Los rechazados no se guardan: cualquiera podría llenar la tabla."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    trigger = models.ForeignKey(Trigger, on_delete=models.CASCADE, related_name="events")
    external_event_id = models.CharField(max_length=200)
    body_sha256 = models.CharField(max_length=64)
    received_at = models.DateTimeField()
    run_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inbound_event"
        verbose_name = "evento recibido"
        verbose_name_plural = "eventos recibidos"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["trigger", "external_event_id"], name="inbound_event_unique"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["received_at"], name="inbound_event_received"),
        ]

    def __str__(self) -> str:
        return self.external_event_id
