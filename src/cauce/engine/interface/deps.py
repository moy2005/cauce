"""Raíz de composición: qué implementación usa cada puerto del motor."""

import os
import socket
from functools import cache
from uuid import UUID

from django.conf import settings
from django.utils import timezone

from cauce.engine.application.engine import Engine
from cauce.engine.application.ports import Dispatcher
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
            reconcile=lambda: engine().reconcile(),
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
    )


@cache
def engine() -> Engine:
    return Engine(
        store=store,
        dispatcher=_dispatcher(),
        versions=runnable_version,
        open_credential=open_credential,
        make_context=live_context,
        now=timezone.now,
    )


def execute(step_id: UUID) -> None:
    engine().execute(step_id, worker_name())
