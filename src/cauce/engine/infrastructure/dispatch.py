"""Despachadores: Celery (workers aparte) o embebido (hilos dentro del servicio web, para el
plan gratuito de Render; ADR 0007). Los dos solo avisan: el estado vive en PostgreSQL."""

import heapq
import itertools
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import structlog
from celery import group, signature
from django.db import close_old_connections

log = structlog.get_logger("cauce.engine")

EXECUTE_STEP = "engine.execute_step"
RECONCILE = "engine.reconcile"


class CeleryDispatcher:
    def dispatch(self, step_ids: Sequence[UUID]) -> None:
        if step_ids:
            group(signature(EXECUTE_STEP, args=(str(i),)) for i in step_ids).apply_async()

    def dispatch_later(self, step_id: UUID, delay_s: float) -> None:
        signature(EXECUTE_STEP, args=(str(step_id),)).apply_async(countdown=max(delay_s, 0))


class EmbeddedDispatcher:
    """Pocos hilos (por defecto 2) y una agenda para reintentos y el reconciliador.

    Arranca con el servicio web (`start`) o al primer aviso. Si el servicio se duerme, lo
    pendiente sigue en la base y el reconciliador lo retoma al despertar.
    """

    def __init__(
        self,
        run_step: Callable[[UUID], None],
        reconcile: Callable[[], object],
        *,
        workers: int = 2,
        reconcile_every_s: float = 60.0,
    ) -> None:
        self._run_step = run_step
        self._reconcile = reconcile
        self._workers = workers
        self._every = reconcile_every_s
        self._lock = threading.Condition()
        self._agenda: list[tuple[float, int, UUID | None]] = []
        self._order = itertools.count()
        self._pool: ThreadPoolExecutor | None = None
        self._clock: threading.Thread | None = None
        self._stopped = False

    def _ensure_started(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(self._workers, thread_name_prefix="cauce-paso")
                self._clock = threading.Thread(target=self._tick, name="cauce-agenda", daemon=True)
                self._clock.start()
                self._schedule(None, self._every)
            return self._pool

    def start(self) -> None:
        """Sin esperar al primer aviso: retoma lo que quedó pendiente al dormirse."""
        self._ensure_started().submit(self._guarded, lambda _x: self._reconcile(), None)

    def _schedule(self, step_id: UUID | None, delay_s: float) -> None:
        heapq.heappush(self._agenda, (time.monotonic() + delay_s, next(self._order), step_id))
        self._lock.notify()

    def dispatch(self, step_ids: Sequence[UUID]) -> None:
        pool = self._ensure_started()
        for step_id in step_ids:
            pool.submit(self._guarded, self._run_step, step_id)

    def dispatch_later(self, step_id: UUID, delay_s: float) -> None:
        self._ensure_started()
        with self._lock:
            self._schedule(step_id, delay_s)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._lock.notify()
        if self._pool:
            self._pool.shutdown(wait=True)

    def _tick(self) -> None:
        while True:
            with self._lock:
                while not self._stopped and (
                    not self._agenda or self._agenda[0][0] > time.monotonic()
                ):
                    wait = self._agenda[0][0] - time.monotonic() if self._agenda else None
                    self._lock.wait(timeout=wait)
                if self._stopped:
                    return
                _, _, step_id = heapq.heappop(self._agenda)
                if step_id is None:
                    self._schedule(None, self._every)
            assert self._pool is not None  # noqa: S101
            if step_id is None:
                self._pool.submit(self._guarded, lambda _x: self._reconcile(), None)
            else:
                self._pool.submit(self._guarded, self._run_step, step_id)

    @staticmethod
    def _guarded(function: Callable[[UUID], object], argument: UUID | None) -> None:
        close_old_connections()
        try:
            function(argument)  # type: ignore[arg-type]
        except Exception:
            log.exception("embedded_task_failed")
        finally:
            close_old_connections()


class InlineDispatcher:
    """Corre todo en el mismo proceso, en orden: para el comando `run_workflow --inline` y
    para las pruebas. Los reintentos esperan con `wait` (en pruebas, adelanta un reloj)."""

    def __init__(self) -> None:
        self.ready: list[UUID] = []
        self.later: list[tuple[float, int, UUID]] = []
        self._order = itertools.count()

    def dispatch(self, step_ids: Sequence[UUID]) -> None:
        self.ready.extend(step_ids)

    def dispatch_later(self, step_id: UUID, delay_s: float) -> None:
        heapq.heappush(self.later, (delay_s, next(self._order), step_id))

    def drain(
        self,
        run_step: Callable[[UUID], None],
        *,
        wait: Callable[[float], None] = time.sleep,
        limit: int = 10_000,
    ) -> int:
        """Corre los pasos listos y, cuando no hay, el reintento más próximo. Devuelve
        cuántos corrió."""
        done = 0
        while done < limit and (self.ready or self.later):
            if not self.ready:
                delay, _, step_id = heapq.heappop(self.later)
                wait(delay)
                self.later = [(d - delay, o, s) for d, o, s in self.later]
                heapq.heapify(self.later)
                self.ready.append(step_id)
            run_step(self.ready.pop(0))
            done += 1
        return done
