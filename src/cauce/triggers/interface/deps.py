"""Raíz de composición: qué implementación usa cada puerto."""

from datetime import timedelta
from functools import cache

from django.conf import settings
from django.utils import timezone

from cauce.engine.api import every_minute
from cauce.shared.infrastructure.encryption import RESEALERS, Keyring, Resealer, get_keyring
from cauce.triggers.application.edge import EdgeSync
from cauce.triggers.application.schedules import fire_due
from cauce.triggers.domain.triggers import RETENTION_DAYS
from cauce.triggers.infrastructure.edge import HttpEdgeClient
from cauce.triggers.infrastructure.store import (
    DjangoTriggerStore,
    count_stale_secrets,
    reseal_secrets,
)

store = DjangoTriggerStore()


def cipher() -> Keyring:
    return get_keyring()


@cache
def edge() -> EdgeSync:
    client = HttpEdgeClient(settings.EDGE_URL, settings.EDGE_SECRET) if settings.EDGE_URL else None
    return EdgeSync(client, store)


def sync_edge() -> None:
    edge().sync(timezone.now())


def public_url(public_id: str) -> str:
    """Con buzón, los webhooks entran por él; sin buzón (local), directo a Django."""
    return f"{(settings.EDGE_URL or settings.SITE_URL).rstrip('/')}/h/{public_id}"


def register() -> None:
    """Se llama al arrancar Django. El orden importa: primero disparar, luego avisar al borde."""
    every_minute("schedules", lambda: fire_due(timezone.now(), store=store))
    every_minute(
        "events", lambda: store.purge_events(timezone.now() - timedelta(days=RETENTION_DAYS))
    )
    every_minute("edge", sync_edge)
    RESEALERS["webhooks"] = Resealer("secretos de webhook", reseal_secrets, count_stale_secrets)
