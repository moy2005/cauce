"""Métricas de las ejecuciones de un espacio (PLAN.md §12)."""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True, slots=True)
class DayStats:
    day: date
    succeeded: int = 0
    failed: int = 0  # incluye las que se pasaron de tiempo
    cancelled: int = 0

    @property
    def total(self) -> int:
        return self.succeeded + self.failed + self.cancelled


@dataclass(frozen=True, slots=True)
class PluginStats:
    """Intentos por tipo de paso: cuántos hubo, cuántos se repitieron y cuánto tardan."""

    plugin: str
    attempts: int
    retries: int
    failures: int
    p50_ms: int | None
    p95_ms: int | None


@dataclass(frozen=True, slots=True)
class RunMetrics:
    days: list[DayStats] = field(default_factory=list)
    plugins: list[PluginStats] = field(default_factory=list)
    p50_ms: int | None = None
    p95_ms: int | None = None
    # Ahora mismo, sin importar el periodo.
    active_runs: int = 0
    queued_steps: int = 0
    # Desde siempre: sobrevive al borrado de ejecuciones de más de 30 días.
    all_time: int = 0

    @property
    def succeeded(self) -> int:
        return sum(day.succeeded for day in self.days)

    @property
    def failed(self) -> int:
        return sum(day.failed for day in self.days)

    @property
    def cancelled(self) -> int:
        return sum(day.cancelled for day in self.days)

    @property
    def finished(self) -> int:
        return self.succeeded + self.failed + self.cancelled

    @property
    def success_rate(self) -> float | None:
        """Porcentaje de éxito. Cancelar es una decisión, no un fallo: no cuenta."""
        judged = self.succeeded + self.failed
        return 100 * self.succeeded / judged if judged else None
