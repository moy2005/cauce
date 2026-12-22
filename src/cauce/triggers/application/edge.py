"""Mantener al día al buzón de Cloudflare: cuándo despertar y qué webhooks son válidos.

El servicio duerme en el plan gratuito y no debe despertar sin motivo: cada minuto despierto
gasta horas compartidas con otros proyectos (PLAN.md §3). Por eso, mientras está despierto,
le deja dicho al buzón la próxima hora en que hará falta.
"""

from datetime import datetime, timedelta

import structlog

from cauce.engine.api import next_due
from cauce.triggers.application.ports import EdgeClient, TriggerStore
from cauce.triggers.domain.edge import Snapshot

log = structlog.get_logger("cauce.triggers")

RESEND_AFTER = timedelta(minutes=10)


def snapshot(store: TriggerStore) -> Snapshot:
    moments: list[datetime] = [m for m in (store.next_fire_at(), next_due()) if m is not None]
    wake = min(moments).replace(second=0, microsecond=0) if moments else None
    return Snapshot(wake, store.active_hooks())


class EdgeSync:
    """Avisa cuando algo cambió y, por si otro proceso avisó algo distinto, cada 10 minutos.
    Si el aviso falla, lo repite al minuto siguiente."""

    def __init__(self, client: EdgeClient | None, store: TriggerStore) -> None:
        self._client = client
        self._store = store
        self._sent: tuple[Snapshot, datetime] | None = None

    def sync(self, now: datetime) -> bool:
        if self._client is None:
            return False
        current = snapshot(self._store)
        if self._sent and self._sent[0] == current and now - self._sent[1] < RESEND_AFTER:
            return False
        try:
            self._client.push(current, now)
        except Exception as error:
            self._sent = None
            log.warning("edge_sync_failed", error=type(error).__name__)
            return False
        self._sent = (current, now)
        return True
