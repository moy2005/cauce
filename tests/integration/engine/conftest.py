"""Un motor de verdad sobre PostgreSQL, con reloj, red y despachador de prueba."""

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from django.utils import timezone

from cauce.engine.application.engine import Engine
from cauce.engine.infrastructure.dispatch import InlineDispatcher
from cauce.engine.infrastructure.models import Run, StepAttempt, StepRun
from cauce.engine.infrastructure.store import DjangoRunStore
from cauce.identity.infrastructure.models import User
from cauce.plugins.api import HttpResponse, StepContext
from cauce.shared.domain.redaction import remember_secrets
from cauce.vault.infrastructure.models import Credential
from cauce.workflows.api import Definition, EdgeSpec, NodeSpec, runnable_version
from cauce.workflows.domain.definition import definition_hash, starter
from cauce.workflows.infrastructure.models import Workflow, WorkflowVersion
from cauce.workflows.infrastructure.store import DjangoWorkflowStore
from cauce.workspaces.infrastructure.models import Workspace
from tests.conftest import MakeUser, MakeWorkspace
from tests.unit.plugins.fakes import FakeSmtp, FakeTables

SECRET = "token-secreto-123"


class Clock:
    """Parte de ayer a mediodía: las pantallas usan la hora real y una fecha fija caduca."""

    def __init__(self) -> None:
        yesterday = datetime.now(UTC) - timedelta(days=1)
        self.current = yesterday.replace(hour=12, minute=0, second=0, microsecond=0)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


@dataclass
class ScriptedHttp:
    """Responde en orden; la última respuesta se repite. Para pasos en paralelo, que no salen
    en un orden fijo, se usa `by_url`."""

    responses: list[HttpResponse] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    by_url: dict[str, HttpResponse] = field(default_factory=dict)

    def request(self, method: str, url: str, **kwargs: Any) -> HttpResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if url in self.by_url:
            return self.by_url[url]
        if not self.responses:
            return HttpResponse(200, {"content-type": "application/json"}, b'{"ok": true}')
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


def reply(status: int, body: bytes = b"{}", headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status, {"content-type": "application/json", **(headers or {})}, body)


def node(key: str, plugin: str = "transform", **fields: Any) -> NodeSpec:
    if plugin == "transform" and "config" not in fields:
        fields["config"] = {"output": {"paso": key}}
    return NodeSpec(key=key, plugin=plugin, **fields)


def edge(source: str, target: str, kind: str = "success", condition: str = "") -> EdgeSpec:
    return EdgeSpec(source, target, kind, condition)


@dataclass(repr=False)
class Harness:
    owner: User
    workspace: Workspace
    clock: Clock
    http: ScriptedHttp
    dispatcher: InlineDispatcher
    engine: Engine
    credential: Credential
    contexts: list[StepContext] = field(default_factory=list)

    def __repr__(self) -> str:  # Hypothesis muestra los argumentos al fallar
        return f"Harness(espacio={self.workspace.slug})"

    def publish(self, *nodes: NodeSpec, edges: tuple[EdgeSpec, ...] = (), **flow: Any) -> UUID:
        """Publica inicio + `nodes`; sin `edges`, los encadena en orden."""
        store, now = DjangoWorkflowStore(), timezone.now()
        info = store.create(
            self.workspace.id, f"Flujo {now.timestamp()}", self.owner.id, now, starter()
        )
        all_nodes = (*starter().nodes, *nodes)
        if not edges:
            keys = [n.key for n in all_nodes]
            edges = tuple(edge(a, b) for a, b in itertools.pairwise(keys))
        definition = Definition(nodes=all_nodes, edges=edges)
        store.edit(self.workspace.id, info.id, lambda _base: definition, now)
        store.publish(
            self.workspace.id, info.id, lambda d, _h: definition_hash(d), self.owner.id, now
        )
        if flow:
            Workflow.objects.filter(id=info.id).update(**flow)
        return WorkflowVersion.objects.filter(workflow_id=info.id).order_by("-number")[0].id

    def start(self, version_id: UUID, data: Any = None, **kwargs: Any) -> UUID:
        run_id, _ = self.engine.start(version_id, data if data is not None else {}, **kwargs)
        return run_id

    def drain(self) -> int:
        return self.dispatcher.drain(
            lambda step_id: self.engine.execute(step_id, "prueba"), wait=self.clock.advance
        )

    def run(self, *nodes: NodeSpec, data: Any = None, **kwargs: Any) -> Run:
        run_id = self.start(self.publish(*nodes, **kwargs), data)
        self.drain()
        return Run.objects.get(id=run_id)


def steps(run: Run | UUID) -> dict[str, StepRun]:
    run_id = run.id if isinstance(run, Run) else run
    return {s.node_key: s for s in StepRun.objects.filter(run_id=run_id)}


def attempts(step: StepRun) -> list[StepAttempt]:
    return list(StepAttempt.objects.filter(step_run=step).order_by("number"))


@pytest.fixture
def harness(make_user: MakeUser, make_workspace: MakeWorkspace) -> Harness:
    owner = make_user()
    workspace = make_workspace(owner)
    clock = Clock()
    http = ScriptedHttp()
    dispatcher = InlineDispatcher()
    contexts: list[StepContext] = []

    def make_context(**kwargs: Any) -> StepContext:
        ctx = StepContext(
            workspace_id=kwargs["workspace_id"],
            node_key=kwargs["node_key"],
            idempotency_key=kwargs["idempotency_key"],
            http=http,
            tables=FakeTables(),
            smtp=FakeSmtp(),
            credential=kwargs["credential"],
            credential_provider=kwargs["credential_provider"],
        )
        contexts.append(ctx)
        return ctx

    def open_credential(workspace_id: UUID, credential_id: UUID) -> tuple[str, dict[str, str]]:
        remember_secrets([SECRET])
        return "http_bearer", {"token": SECRET}

    engine = Engine(
        store=DjangoRunStore(),
        dispatcher=dispatcher,
        versions=runnable_version,
        open_credential=open_credential,
        make_context=make_context,
        now=clock,
        random=lambda: 0.5,
        on_commit=lambda function: function(),
    )
    credential = Credential.objects.create(
        workspace=workspace, name="api", provider="http_bearer", ciphertext=b"x", key_id="0" * 8
    )
    return Harness(owner, workspace, clock, http, dispatcher, engine, credential, contexts)
