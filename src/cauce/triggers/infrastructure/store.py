"""Disparadores en PostgreSQL."""

import builtins
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Max, Min, Q

from cauce.shared.infrastructure.encryption import get_keyring
from cauce.triggers.application.ports import Sealed
from cauce.triggers.domain.triggers import (
    CronInfo,
    DueCron,
    Kind,
    Receiver,
    TriggerInfo,
    WebhookInfo,
    secret_context,
)
from cauce.triggers.infrastructure.models import (
    CronTrigger,
    InboundEvent,
    Trigger,
    WebhookTrigger,
)

REJECTION_EVERY = timedelta(minutes=1)


def _info(row: Trigger, last_event_at: datetime | None) -> TriggerInfo:
    webhook = cron = None
    if row.kind == Kind.WEBHOOK:
        w = row.webhook
        webhook = WebhookInfo(
            w.public_id, w.signature_mode, last_event_at, w.last_rejected_at, w.last_rejection
        )
    else:
        c = row.cron
        cron = CronInfo(
            c.expression,
            c.timezone,
            c.overlap,
            c.next_fire_at,
            c.last_fired_at,
            c.last_skipped_at,
        )
    return TriggerInfo(
        id=row.id,
        workspace_id=row.workflow.workspace_id,
        workflow_id=row.workflow_id,
        workflow_name=row.workflow.name,
        workflow_status=row.workflow.status,
        kind=row.kind,
        name=row.name,
        enabled=row.enabled,
        created_at=row.created_at,
        webhook=webhook,
        cron=cron,
    )


class DjangoTriggerStore:
    def list(
        self, workspace_id: UUID, workflow_id: UUID | None = None
    ) -> builtins.list[TriggerInfo]:
        rows = Trigger.objects.select_related("workflow", "webhook", "cron").filter(
            workflow__workspace_id=workspace_id
        )
        if workflow_id is not None:
            rows = rows.filter(workflow_id=workflow_id)
        found = list(rows.order_by("workflow__name", "created_at"))
        latest = dict(
            InboundEvent.objects.filter(trigger__in=found)
            .values_list("trigger_id")
            .annotate(last=Max("received_at"))
        )
        return [_info(row, latest.get(row.id)) for row in found]

    def get(self, workspace_id: UUID, trigger_id: UUID) -> TriggerInfo | None:
        row = (
            Trigger.objects.select_related("workflow", "webhook", "cron")
            .filter(id=trigger_id, workflow__workspace_id=workspace_id)
            .first()
        )
        if row is None:
            return None
        last = row.events.aggregate(last=Max("received_at"))["last"]
        return _info(row, last)

    def count(self, workflow_id: UUID) -> int:
        return Trigger.objects.filter(workflow_id=workflow_id).count()

    @transaction.atomic
    def create_webhook(
        self,
        trigger_id: UUID,
        workflow_id: UUID,
        name: str,
        public_id: str,
        mode: str,
        sealed: Sealed,
        user_id: UUID,
        now: datetime,
    ) -> None:
        self._create(trigger_id, workflow_id, Kind.WEBHOOK, name, user_id, now)
        WebhookTrigger.objects.create(
            trigger_id=trigger_id,
            public_id=public_id,
            signature_mode=mode,
            secret_ciphertext=sealed.ciphertext,
            key_id=sealed.key_id,
        )

    @transaction.atomic
    def create_cron(
        self,
        trigger_id: UUID,
        workflow_id: UUID,
        name: str,
        schedule: Mapping[str, Any],
        user_id: UUID,
        now: datetime,
    ) -> None:
        self._create(trigger_id, workflow_id, Kind.CRON, name, user_id, now)
        CronTrigger.objects.create(trigger_id=trigger_id, **schedule)

    @staticmethod
    def _create(
        trigger_id: UUID, workflow_id: UUID, kind: str, name: str, user_id: UUID, now: datetime
    ) -> None:
        Trigger.objects.create(
            id=trigger_id,
            workflow_id=workflow_id,
            kind=kind,
            name=name,
            created_by_id=user_id,
            created_at=now,
        )

    def rename(self, trigger_id: UUID, name: str) -> None:
        Trigger.objects.filter(id=trigger_id).update(name=name)

    def set_mode(self, trigger_id: UUID, mode: str) -> None:
        WebhookTrigger.objects.filter(trigger_id=trigger_id).update(signature_mode=mode)

    def set_secret(self, trigger_id: UUID, sealed: Sealed) -> None:
        WebhookTrigger.objects.filter(trigger_id=trigger_id).update(
            secret_ciphertext=sealed.ciphertext,
            key_id=sealed.key_id,
            last_rejected_at=None,
            last_rejection="",
        )

    def set_schedule(self, trigger_id: UUID, schedule: Mapping[str, Any]) -> None:
        CronTrigger.objects.filter(trigger_id=trigger_id).update(**schedule)

    def set_enabled(self, trigger_id: UUID, enabled: bool) -> None:
        Trigger.objects.filter(id=trigger_id).update(enabled=enabled)

    def delete(self, workspace_id: UUID, trigger_id: UUID) -> bool:
        deleted, _ = Trigger.objects.filter(
            id=trigger_id, workflow__workspace_id=workspace_id
        ).delete()
        return deleted > 0

    # Webhooks

    def receiver(self, public_id: str) -> Receiver | None:
        row = (
            WebhookTrigger.objects.select_related("trigger__workflow")
            .filter(public_id=public_id, trigger__enabled=True)
            .first()
        )
        if row is None:
            return None
        return Receiver(
            trigger_id=row.trigger_id,
            workspace_id=row.trigger.workflow.workspace_id,
            workflow_id=row.trigger.workflow_id,
            signature_mode=row.signature_mode,
            ciphertext=bytes(row.secret_ciphertext),
        )

    def register_event(
        self, trigger_id: UUID, event_id: str, body_sha256: str, received_at: datetime
    ) -> tuple[UUID, bool]:
        """Si llegan dos a la vez, el segundo espera al primero y luego lo encuentra."""
        try:
            with transaction.atomic():
                row = InboundEvent.objects.create(
                    trigger_id=trigger_id,
                    external_event_id=event_id,
                    body_sha256=body_sha256,
                    received_at=received_at,
                )
        except IntegrityError:
            existing = (
                InboundEvent.objects.filter(trigger_id=trigger_id, external_event_id=event_id)
                .values_list("id", flat=True)
                .first()
            )
            if existing is None:  # no era un repetido: por ejemplo, borraron el disparador
                raise
            return existing, False
        return row.id, True

    def set_event_run(self, event_row_id: UUID, run_id: UUID) -> None:
        InboundEvent.objects.filter(id=event_row_id).update(run_id=run_id)

    def note_rejection(self, trigger_id: UUID, reason: str, now: datetime) -> None:
        """Como mucho una escritura por minuto: rechazar no puede costar caro."""
        WebhookTrigger.objects.filter(trigger_id=trigger_id).filter(
            Q(last_rejected_at__isnull=True) | Q(last_rejected_at__lt=now - REJECTION_EVERY)
        ).update(last_rejected_at=now, last_rejection=reason[:200])

    def purge_events(self, before: datetime) -> int:
        old = InboundEvent.objects.filter(received_at__lt=before).values_list("id", flat=True)
        return InboundEvent.objects.filter(id__in=list(old[:5000])).delete()[0]

    # Horarios

    def take_due(self, now: datetime) -> DueCron | None:
        row = (
            CronTrigger.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("trigger__workflow")
            .filter(trigger__enabled=True, next_fire_at__lte=now)
            .order_by("next_fire_at")
            .first()
        )
        if row is None or row.next_fire_at is None:
            return None
        return DueCron(
            trigger_id=row.trigger_id,
            workspace_id=row.trigger.workflow.workspace_id,
            workflow_id=row.trigger.workflow_id,
            expression=row.expression,
            timezone=row.timezone,
            overlap=row.overlap,
            next_fire_at=row.next_fire_at,
        )

    def advance_cron(
        self,
        trigger_id: UUID,
        next_fire_at: datetime | None,
        *,
        fired_at: datetime | None = None,
        skipped_at: datetime | None = None,
    ) -> None:
        changes: dict[str, Any] = {"next_fire_at": next_fire_at}
        if fired_at:
            changes["last_fired_at"] = fired_at
        if skipped_at:
            changes["last_skipped_at"] = skipped_at
        CronTrigger.objects.filter(trigger_id=trigger_id).update(**changes)

    # Buzón: solo flujos activos; por uno en pausa no vale la pena despertar.

    def next_fire_at(self) -> datetime | None:
        rows = CronTrigger.objects.filter(trigger__enabled=True, trigger__workflow__status="active")
        first: datetime | None = rows.aggregate(first=Min("next_fire_at"))["first"]
        return first

    def active_hooks(self) -> tuple[str, ...]:
        rows = WebhookTrigger.objects.filter(
            trigger__enabled=True, trigger__workflow__status="active"
        )
        return tuple(rows.order_by("public_id").values_list("public_id", flat=True))


# Rotación de llaves


def reseal_secrets() -> int:
    keyring, done = get_keyring(), 0
    for row in WebhookTrigger.objects.exclude(key_id=keyring.primary_id).iterator(chunk_size=200):
        sealed = keyring.reseal(row.secret_ciphertext, secret_context(row.trigger_id))
        done += WebhookTrigger.objects.filter(trigger_id=row.trigger_id, key_id=row.key_id).update(
            secret_ciphertext=sealed.ciphertext, key_id=sealed.key_id
        )
    return done


def count_stale_secrets() -> int:
    return WebhookTrigger.objects.exclude(key_id=get_keyring().primary_id).count()


def count_unreadable_secrets() -> int:
    keyring = get_keyring()
    rows = WebhookTrigger.objects.values_list("trigger_id", "secret_ciphertext")
    return sum(
        not keyring.can_open(sealed, secret_context(trigger_id))
        for trigger_id, sealed in rows.iterator(chunk_size=200)
    )
