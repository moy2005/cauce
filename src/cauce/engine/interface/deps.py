"""Raíz de composición: qué implementación usa cada puerto del motor."""

import os
import socket
from functools import cache
from uuid import UUID

from django.conf import settings
from django.utils import timezone

from cauce.engine.application.engine import Engine
from cauce.engine.application.ports import Dispatcher
from cauce.engine.application.ticks import tick
from cauce.engine.infrastructure.dispatch import CeleryDispatcher, EmbeddedDispatcher
from cauce.engine.infrastructure.store import DjangoRunStore
from cauce.plugins.api import live_context
from cauce.vault.api import open_credential
from cauce.workflows.api import runnable_version

store = DjangoRunStore()


def worker_name() -> str:
    """Dueño del arrendamiento: identifica el proceso que corre el paso."""
    return f"{socket.gethostname()}:{os.getpid()}"[:80]


def _dispatcher() -> Dispatcher:
    if settings.DISPATCHER == "embedded":
        return EmbeddedDispatcher(
            run_step=lambda step_id: engine().execute(step_id, worker_name()),
            reconcile=lambda: tick(engine()),
        )
    return CeleryDispatcher()


def build_engine(dispatcher: Dispatcher) -> Engine:
    return Engine(
        store=store,
        dispatcher=dispatcher,
        versions=runnable_version,
        open_credential=open_credential,
        make_context=live_context,
        now=timezone.now,
        runs_per_day=settings.RUNS_PER_DAY,
    )


@cache
def engine() -> Engine:
    return build_engine(_dispatcher())


def start_background() -> None:
    """Al arrancar el servicio web. Con el despachador embebido pone en marcha la agenda y
    pasa el reconciliador de inmediato; con Celery no hace nada, para eso está Beat."""
    dispatcher = engine().dispatcher
    if isinstance(dispatcher, EmbeddedDispatcher):
        dispatcher.start()


def execute(step_id: UUID) -> None:
    engine().execute(step_id, worker_name())
