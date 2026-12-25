"""El motor: planificador por nodos listos (PLAN.md §5, ADR 0002 y 0003).

- `start` crea la ejecución y un paso por nodo; al confirmar, `advance`.
- `advance` toma los pasos sin dependencias pendientes y los despacha.
- `execute` corre un paso: toma el arrendamiento, evalúa la configuración, llama al plugin
  y guarda el intento. Al terminar resuelve sus aristas salientes y vuelve a `advance`.
- `reconcile` recupera lo que un proceso muerto o un aviso perdido dejaron a medias.

Cada cambio de estado es un `UPDATE … WHERE estado = …`: si dos procesos compiten, solo uno
gana, así un aviso duplicado no corre dos veces el mismo paso.
"""

import json
import random as random_module
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from django.db import transaction

from cauce.engine.application.ports import ContextFactory, CredentialOpener, Dispatcher, RunStore
from cauce.engine.application.replay import template_data
from cauce.engine.domain.retry import backoff, can_retry
from cauce.engine.domain.routing import Decision, Outcome, Route, decide, has_error_route
from cauce.engine.domain.runs import (
    LEASE_GRACE_S,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_RUN_SECONDS,
    QUOTA_WINDOW,
    REQUEUE_AFTER_S,
    TRUNCATED,
    Claim,
    Finish,
    InputTooLargeError,
    NewStep,
    NotPublishedError,
    QuotaExceededError,
    RunFinishedError,
    RunInfo,
    RunNotRetryableError,
    StepHeader,
)
from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.plugins.api import (
    TRIGGER,
    PluginError,
    StopBranch,
    TransientError,
    WaitFor,
    get_plugin,
)
from cauce.shared.api import NotFoundError, clean_json, step_name
from cauce.shared.domain.redaction import redact, secret_scope
from cauce.templating.api import TemplateProblemError, evaluate, render_value
from cauce.workflows.api import NodeSpec, RunnableVersion

log = structlog.get_logger("cauce.engine")

LOST = "worker_lost"
TRIGGER_RETRIES = 3  # el inicio solo copia la entrada: repetirlo no tiene efectos


@dataclass(frozen=True, slots=True)
class Plan:
    """Una versión lista para ejecutar: nodos por clave y aristas salientes de cada uno."""

    version: RunnableVersion
    nodes: dict[str, NodeSpec]
    outgoing: dict[str, tuple[Route, ...]]
    incoming: dict[str, int]

    @classmethod
    def of(cls, version: RunnableVersion) -> "Plan":
        definition = version.definition
        nodes = {node.key: node for node in definition.nodes}
        outgoing: dict[str, list[Route]] = {key: [] for key in nodes}
        incoming = dict.fromkeys(nodes, 0)
        for edge in definition.edges:
            outgoing[edge.source].append(Route(edge.source, edge.target, edge.kind, edge.condition))
            incoming[edge.target] += 1
        return cls(version, nodes, {k: tuple(v) for k, v in outgoing.items()}, incoming)


@dataclass(frozen=True, slots=True)
class Result:
    """Lo que devolvió un plugin, antes de decidir qué hacer con el paso."""

    kind: str  # ok | stopped | waiting | transient | permanent
    output: Any = None
    code: str = ""
    message: str = ""
    retry_after: float | None = None  # en «waiting», cuánto esperar
    http_status: int | None = None

    @property
    def failed(self) -> bool:
        return self.kind in {"transient", "permanent"}


def _http_status(code: str) -> int | None:
    if code.startswith("http_") and code[5:].isdigit():
        return int(code[5:])
    return None


def _fit(output: Any) -> Any:
    """La salida se guarda como JSON de hasta 64 KB; si pasa, queda solo un aviso."""
    # Primero a tipos JSON (`default=str`), luego sin lo que PostgreSQL no acepta.
    output = clean_json(json.loads(json.dumps(output, default=str)))
    text = json.dumps(output, ensure_ascii=False)
    size = len(text.encode())
    if size > MAX_OUTPUT_BYTES:
        return {TRUNCATED: f"La salida pesaba {size // 1024} KB y el máximo es 64 KB."}
    return output


@dataclass
class Engine:
    store: RunStore
    dispatcher: Dispatcher
    versions: Callable[[UUID], RunnableVersion | None]
    open_credential: CredentialOpener
    make_context: ContextFactory
    now: Callable[[], datetime]
    random: Callable[[], float] = random_module.random
    runs_per_day: int = 0  # por espacio; 0 = sin tope
    on_commit: Callable[[Callable[[], None]], None] = transaction.on_commit
    _plans: dict[UUID, Plan] = field(default_factory=dict)

    # Versiones: son inmutables, así que se guardan en memoria.

    def plan(self, version_id: UUID) -> Plan:
        cached = self._plans.get(version_id)
        if cached is None:
            version = self.versions(version_id)
            if version is None:
                raise NotPublishedError
            if len(self._plans) > 256:
                self._plans.clear()
            cached = self._plans[version_id] = Plan.of(version)
        return cached

    # Disparo

    def start(
        self,
        version_id: UUID,
        input: Any,
        *,
        idempotency_key: str | None = None,
        trigger_id: UUID | None = None,
        parent_id: UUID | None = None,
        reuse: Mapping[str, tuple[Any, bool]] | None = None,
    ) -> tuple[UUID, bool]:
        """Crea la ejecución; si la clave de idempotencia ya existe, devuelve la anterior."""
        input = clean_json(input)
        if len(json.dumps(input, ensure_ascii=False).encode()) > MAX_INPUT_BYTES:
            raise InputTooLargeError
        plan = self.plan(version_id)
        reuse = reuse or {}
        steps = [
            NewStep(
                node_key=key,
                remaining_deps=count,
                # El inicio no tiene aristas entrantes: está listo desde el principio.
                taken_deps=1 if count == 0 else 0,
                reuse=key in reuse,
                output=reuse[key][0] if key in reuse else None,
                stopped=reuse[key][1] if key in reuse else False,
            )
            for key, count in plan.incoming.items()
        ]
        now = self.now()
        with transaction.atomic():
            run_id, created = self.store.create(
                version_id=version_id,
                input=input,
                idempotency_key=idempotency_key,
                trigger_id=trigger_id,
                parent_id=parent_id,
                now=now,
                deadline=now + timedelta(seconds=MAX_RUN_SECONDS),
                steps=steps,
            )
            if created:
                # Ya contada esta: si se pasa, se deshace. Un repetido nunca gasta cuota.
                self._check_quota(plan.version.workspace_id, now)
                self.on_commit(lambda: self.advance(run_id))
        log.info("run_started" if created else "run_duplicate", run=str(run_id))
        return run_id, created

    def _check_quota(self, workspace_id: UUID, now: datetime) -> None:
        if not self.runs_per_day:
            return
        if self.store.count_since(workspace_id, now - QUOTA_WINDOW) > self.runs_per_day:
            raise QuotaExceededError

    def advance(self, run_id: UUID) -> None:
        """Arranca la ejecución si hay cupo y despacha los pasos listos."""
        run = self.store.run(run_id)
        if run is None:
            return
        plan = self.plan(run.version_id)
        if run.status == RunStatus.QUEUED:
            limit = plan.version.max_concurrency
            if not self.store.start(run_id, run.workflow_id, limit, self.now()):
                return  # sin cupo: espera en cola y se promueve cuando termine otra
        elif run.status != RunStatus.RUNNING:
            return
        while True:
            with transaction.atomic():
                self.store.lock(run_id)
                ready, reused = self.store.take_ready(run_id, self.now())
                for key, stopped in reused:
                    outcome = Outcome.STOPPED if stopped else Outcome.SUCCEEDED
                    decisions = self._decisions(run, plan, key, outcome, strict=False)
                    self._resolve(run_id, plan, decisions)
            if ready:
                self.dispatcher.dispatch(ready)
            if not reused:
                break
        self._close_if_done(run)

    # Ejecución de un paso

    def execute(self, step_id: UUID, owner: str) -> None:
        header = self.store.header(step_id)
        if header is not None and header.status == StepStatus.WAITING:
            self._wake(header)
            return
        if header is None or header.status not in {StepStatus.QUEUED, StepStatus.RETRYING}:
            return  # aviso repetido o paso cancelado
        plan = self.plan(header.version_id)
        node = plan.nodes[header.node_key]
        now = self.now()
        lease_until = now + timedelta(seconds=node.timeout_s + LEASE_GRACE_S)
        claim = self.store.claim(step_id, owner, now, lease_until)
        if claim is None:
            return
        run = self.store.run(claim.run_id)
        if run is None:
            return
        result = self._run_node(run, node)
        self._complete(run, plan, node, claim, result)

    def _wake(self, header: StepHeader) -> None:
        """Terminó la espera: el paso cierra con la salida que dejó guardada."""
        run = self.store.run(header.run_id)
        if run is None or header.due_at is None or header.due_at > self.now():
            return
        plan = self.plan(header.version_id)
        node = plan.nodes[header.node_key]
        self._complete(run, plan, node, self._claim_of(header), Result("ok", output=header.output))

    def _claim_of(self, header: StepHeader) -> Claim:
        return Claim(
            header.id,
            header.run_id,
            header.node_key,
            header.attempts,
            header.lease_owner,
            self.now(),
        )

    def _template_data(self, run: RunInfo) -> dict[str, Any]:
        return template_data(run, self.store.steps(run.id))

    def _run_node(self, run: RunInfo, node: NodeSpec) -> Result:
        if node.plugin == TRIGGER:
            return Result("ok", output=run.input)
        info = get_plugin(node.plugin)
        if info is None or info.plugin is None:
            return Result("permanent", code="unknown_plugin", message="Tipo de paso desconocido.")
        with secret_scope():
            try:
                config = render_value(dict(node.config), self._template_data(run))
                provider, values = (
                    self.open_credential(run.workspace_id, node.credential_id)
                    if node.credential_id
                    else (None, None)
                )
                ctx = self.make_context(
                    workspace_id=run.workspace_id,
                    node_key=node.key,
                    idempotency_key=f"{run.id}:{node.key}",
                    credential=values,
                    credential_provider=provider,
                    timeout_s=float(node.timeout_s),
                )
                output = info.plugin().run(config, ctx)
                return Result("ok", output=_fit(redact(output)))
            except StopBranch as stop:
                return Result("stopped", output={"passed": False, "reason": redact(str(stop))})
            except WaitFor as wait:
                output = _fit(redact(wait.output))
                return Result("waiting", output=output, retry_after=wait.seconds)
            except TransientError as error:
                return Result(
                    "transient",
                    code=error.code,
                    message=redact(error.message),
                    retry_after=error.retry_after,
                    http_status=_http_status(error.code),
                )
            except PluginError as error:
                return Result(
                    "permanent",
                    code=error.code,
                    message=redact(error.message),
                    http_status=_http_status(error.code),
                )
            except TemplateProblemError as error:
                return Result("permanent", code="template_error", message=redact(str(error)))
            except NotFoundError:
                return Result(
                    "permanent", code="credential_missing", message="La credencial ya no existe."
                )
            except Exception as error:  # el plugin falló de una forma no prevista
                log.exception("step_crashed", run=str(run.id), node=node.key)
                return Result(
                    "permanent",
                    code="unexpected",
                    message=f"Error inesperado en el paso: {type(error).__name__}.",
                )

    def _decisions(
        self,
        run: RunInfo,
        plan: Plan,
        key: str,
        outcome: str,
        *,
        strict: bool,
        extra: Mapping[str, Any] | None = None,
    ) -> list[Decision]:
        """Aristas tomadas. Con `strict`, una condición que no se puede evaluar lanza
        `TemplateProblemError`; si no, esa arista simplemente no se toma."""
        outgoing = plan.outgoing[key]
        if not any(route.condition for route in outgoing):
            return decide(outgoing, outcome, lambda _c: True)
        data = self._template_data(run)
        if extra:
            data["nodes"][key] = dict(extra)

        def holds(condition: str) -> bool:
            try:
                return bool(evaluate(condition, data))
            except TemplateProblemError:
                if strict:
                    raise
                return False

        return decide(outgoing, outcome, holds)

    def _complete(
        self, run: RunInfo, plan: Plan, node: NodeSpec, claim: Claim, result: Result
    ) -> None:
        now = self.now()
        if result.kind == "waiting":
            delay = result.retry_after or 0.0
            until = now + timedelta(seconds=delay)
            waiting = Finish(StepStatus.WAITING, "", output=result.output, next_attempt_at=until)
            if self.store.finish(claim, waiting, now):
                self.dispatcher.dispatch_later(claim.step_id, delay)
            return
        retries = TRIGGER_RETRIES if node.plugin == TRIGGER else node.retry_max
        if (
            result.kind == "transient"
            and run.status == RunStatus.RUNNING
            and can_retry(claim.attempt, retries)
        ):
            delay = backoff(claim.attempt, random=self.random, retry_after=result.retry_after)
            retrying = Finish(
                StepStatus.RETRYING,
                "lost" if result.code == LOST else "retry",
                error_code=result.code,
                error_message=result.message,
                http_status=result.http_status,
                next_attempt_at=now + timedelta(seconds=delay),
            )
            if self.store.finish(claim, retrying, now):
                self.dispatcher.dispatch_later(claim.step_id, delay)
                log.info("step_retry", run=str(run.id), node=node.key, delay=round(delay, 1))
            return

        decisions: list[Decision] = []
        if not result.failed:
            outcome = Outcome.STOPPED if result.kind == "stopped" else Outcome.SUCCEEDED
            try:
                decisions = self._decisions(
                    run, plan, node.key, outcome, strict=True, extra={"output": result.output}
                )
            except TemplateProblemError as error:
                result = Result(
                    "permanent", code="condition_error", message=f"Condición de una arista: {error}"
                )
        if result.failed:
            failure = {"code": result.code, "message": result.message}
            decisions = self._decisions(
                run, plan, node.key, Outcome.FAILED, strict=False, extra={"error": failure}
            )
            finish = Finish(
                StepStatus.FAILED,
                "lost" if result.code == LOST else "failed",
                error_code=result.code,
                error_message=result.message,
                http_status=result.http_status,
            )
        else:
            finish = Finish(
                StepStatus.SUCCEEDED,
                "stopped" if result.kind == "stopped" else "succeeded",
                output=result.output,
                stopped=result.kind == "stopped",
                http_status=_status_of(result.output),
            )
        stop_run = (
            result.failed
            and not has_error_route(plan.outgoing[node.key])
            and node.on_error == "stop"
        )
        with transaction.atomic():
            self.store.lock(run.id)
            if not self.store.finish(claim, finish, now):
                return  # el arrendamiento se perdió o cancelaron la ejecución
            if stop_run:
                message = f"El paso «{step_name(node.key)}» falló: {result.message}"
                if self.store.close(run.id, RunStatus.FAILED, now, "step_failed", message):
                    self.store.cancel_open(run.id, now)
                    self.on_commit(lambda: self._promote(run.workflow_id))
                return
            self._resolve(run.id, plan, decisions)
            self.on_commit(lambda: self.advance(run.id))

    def _resolve(self, run_id: UUID, plan: Plan, decisions: list[Decision]) -> None:
        """Descuenta cada arista en su destino; un destino sin aristas tomadas se salta, y
        el salto se propaga hacia abajo."""
        pending = [decisions]
        while pending:
            for decision in pending.pop():
                counters = self.store.resolve(run_id, decision.target, decision.taken)
                if counters is None:
                    continue
                remaining, taken = counters
                if (
                    remaining == 0
                    and taken == 0
                    and self.store.skip(run_id, decision.target, self.now())
                ):
                    outgoing = plan.outgoing[decision.target]
                    pending.append(decide(outgoing, Outcome.SKIPPED, lambda _c: False))

    def _close_if_done(self, run: RunInfo) -> None:
        if self.store.open_count(run.id) == 0 and self.store.close(
            run.id, RunStatus.SUCCEEDED, self.now()
        ):
            log.info("run_finished", run=str(run.id))
            self._promote(run.workflow_id)

    def _promote(self, workflow_id: UUID) -> None:
        """Arranca ejecuciones en cola del flujo, si hay cupo."""
        for run_id in self.store.queued_runs(workflow_id, limit=20):
            self.advance(run_id)

    # Acciones de quien opera

    def cancel(self, run_id: UUID) -> None:
        run = self.store.run(run_id)
        if run is None:
            raise NotFoundError
        now = self.now()
        with transaction.atomic():
            if not self.store.close(
                run_id, RunStatus.CANCELLED, now, "cancelled", "Se canceló la ejecución."
            ):
                raise RunFinishedError
            self.store.cancel_open(run_id, now)
        self._promote(run.workflow_id)

    def retry(self, run_id: UUID) -> UUID:
        """Reintentar desde el fallo: una ejecución hija que reutiliza los pasos buenos."""
        parent = self.store.run(run_id)
        if parent is None:
            raise NotFoundError
        if parent.status not in RunStatus.RETRYABLE:
            raise RunNotRetryableError
        reuse = {
            step.node_key: (step.output, step.stopped)
            for step in self.store.steps(run_id)
            if step.status == StepStatus.SUCCEEDED
        }
        child, _ = self.start(parent.version_id, parent.input, parent_id=parent.id, reuse=reuse)
        return child

    # Reconciliador

    def reconcile(self) -> dict[str, int]:
        """Cada minuto: pasos de procesos muertos, avisos perdidos, ejecuciones vencidas,
        cola de cada flujo y datos viejos (PLAN.md §5)."""
        now = self.now()
        # Primero las vencidas: tras restaurar una copia o un apagón largo, sus pasos no
        # deben volver a llamar a nadie.
        overdue = self.store.overdue_runs(now)
        for run_id in overdue:
            self._time_out(run_id)
        lost = self.store.expired_leases(now)
        for header in lost:
            self._lost(header)
        again = self.store.stale_queued(now - timedelta(seconds=REQUEUE_AFTER_S))
        again += self.store.due_steps(now)
        if again:
            self.dispatcher.dispatch(again)
        stalled = self.store.stalled_runs()
        for run_id in stalled:
            self.advance(run_id)
        for workflow_id in self.store.waiting_workflows():
            self._promote(workflow_id)
        purged = self.store.purge(now)
        summary = {
            "lost": len(lost),
            "redispatched": len(again),
            "resumed": len(stalled),
            "timed_out": len(overdue),
            "purged": purged,
        }
        if any(summary.values()):
            log.info("reconciled", **summary)
        return summary

    def next_due(self) -> datetime | None:
        """Cuándo hace falta que el servicio esté despierto: ya, si hay pasos por correr; a
        la hora del próximo reintento o espera; nunca (`None`), si no hay nada en curso."""
        if self.store.has_pending_work():
            return self.now()
        return self.store.next_scheduled()

    def _lost(self, header: StepHeader) -> None:
        run = self.store.run(header.run_id)
        if run is None:
            return
        plan = self.plan(header.version_id)
        claim = self._claim_of(header)
        lost = Result(
            "transient",
            code=LOST,
            message="El proceso que corría el paso dejó de responder.",
        )
        self._complete(run, plan, plan.nodes[header.node_key], claim, lost)

    def _time_out(self, run_id: UUID) -> None:
        run = self.store.run(run_id)
        if run is None:
            return
        now = self.now()
        with transaction.atomic():
            message = f"La ejecución pasó de {MAX_RUN_SECONDS // 60} minutos."
            if not self.store.close(run_id, RunStatus.TIMED_OUT, now, "timed_out", message):
                return
            self.store.cancel_open(run_id, now)
        self._promote(run.workflow_id)


def _status_of(output: Any) -> int | None:
    status = output.get("status") if isinstance(output, dict) else None
    return status if isinstance(status, int) and 100 <= status < 600 else None
