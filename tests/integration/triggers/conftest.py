"""Un espacio con un flujo publicado y disparadores de verdad, sin broker ni red."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import pytest
from django.test import Client
from django.utils import timezone

from cauce.engine.infrastructure.models import Run
from cauce.engine.interface import deps as engine_deps
from cauce.identity.infrastructure.models import User
from cauce.triggers.application import triggers
from cauce.triggers.domain.signatures import sign_standard
from cauce.triggers.domain.triggers import TriggerInfo
from cauce.triggers.interface import deps
from cauce.workflows.infrastructure.models import Workflow, WorkflowVersion
from cauce.workspaces.api import Access, get_access
from cauce.workspaces.interface import deps as workspace_deps
from tests.integration.engine.conftest import Harness, harness, node

__all__ = ["harness"]

EDGE_SECRET = "secreto-de-prueba-del-buzon-32-caracteres"


@dataclass
class Setup:
    harness: Harness
    access: Access
    workflow_id: UUID
    client: Client

    @property
    def owner(self) -> User:
        return self.harness.owner

    @property
    def slug(self) -> str:
        return self.harness.workspace.slug

    def webhook(self, mode: str = "standard") -> tuple[TriggerInfo, str]:
        return triggers.create_webhook(
            self.access,
            self.workflow_id,
            "Pedidos",
            mode,
            ip="",
            now=timezone.now(),
            store=deps.store,
            cipher=deps.cipher(),
        )

    def cron(
        self, expression: str = "0 9 * * 1", overlap: str = "skip", now: datetime | None = None
    ) -> TriggerInfo:
        return triggers.create_cron(
            self.access,
            self.workflow_id,
            "Semanal",
            expression,
            "America/Mexico_City",
            overlap,
            ip="",
            now=now or timezone.now(),
            store=deps.store,
            min_minutes=1,
        )

    def runs(self) -> list[Run]:
        return list(Run.objects.filter(version__workflow_id=self.workflow_id).order_by("id"))

    def set_status(self, status: str) -> None:
        Workflow.objects.filter(id=self.workflow_id).update(status=status)

    def send(
        self,
        info: TriggerInfo,
        secret: str,
        body: Any = None,
        *,
        event_id: str = "msg_1",
        timestamp: int | None = None,
        raw: bytes | None = None,
        content_type: str = "application/json",
        **headers: str,
    ) -> Any:
        assert info.webhook
        content = raw if raw is not None else json.dumps(body or {"total": 120}).encode()
        ts = timestamp if timestamp is not None else int(timezone.now().timestamp())
        signed = {
            "webhook-id": event_id,
            "webhook-timestamp": str(ts),
            "webhook-signature": sign_standard(secret, event_id, ts, content),
        } | {name.replace("_", "-"): value for name, value in headers.items()}
        return Client().post(
            f"/h/{info.webhook.public_id}",
            data=content,
            content_type=content_type,
            headers=signed,
        )


@pytest.fixture
def setup(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    version = harness.publish(node("armar", config={"output": {"x": "{{ trigger.body.total }}"}}))
    workflow_id = WorkflowVersion.objects.get(id=version).workflow_id
    engine = engine_deps.engine()
    monkeypatch.setattr(engine.dispatcher, "dispatch", lambda ids: None)
    access = get_access(harness.workspace.slug, harness.owner.id, store=workspace_deps.store)
    client = Client()
    client.force_login(harness.owner)
    edge = deps.edge  # una prueba puede reemplazarlo
    edge.cache_clear()
    yield Setup(harness, access, workflow_id, client)
    edge.cache_clear()
