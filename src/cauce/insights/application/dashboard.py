"""El panel del espacio: junta lo que otros módulos ya saben. No guarda nada."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.utils import timezone

from cauce.engine.api import (
    RunFilters,
    RunMetrics,
    RunStatus,
    RunSummary,
    list_runs,
    run_metrics,
)
from cauce.insights.domain.charts import Chart, DayCount, bar_chart
from cauce.workflows.api import list_workflows
from cauce.workspaces.api import Access

PERIODS = (7, 30)
RECENT = 8
FAILURES = 20  # fallos que se revisan para saber cuáles siguen sin resolverse


@dataclass(frozen=True, slots=True)
class Dashboard:
    days: int
    metrics: RunMetrics
    chart: Chart
    recent: list[RunSummary]
    pending: list[RunSummary]  # flujos cuya última ejecución falló
    has_workflows: bool


def _pending(access: Access, failures: list[RunSummary]) -> list[RunSummary]:
    """Un fallo deja de pedir atención cuando su flujo volvió a correr después."""
    pending = []
    seen = set()
    for run in failures:
        if run.workflow_id in seen:
            continue
        seen.add(run.workflow_id)
        latest = list_runs(access, RunFilters(workflow_id=run.workflow_id), limit=1)
        if latest and latest[0].id == run.id:
            pending.append(run)
    return pending


def dashboard(access: Access, days: int, *, now: datetime) -> Dashboard:
    today = timezone.localdate(now)
    first = today - timedelta(days=days - 1)
    since = timezone.make_aware(datetime.combine(first, time.min))
    metrics = run_metrics(access, since)
    by_day = {item.day: item for item in metrics.days}
    counts = []
    for offset in range(days):  # también los días sin ejecuciones
        day = first + timedelta(days=offset)
        found = by_day.get(day)
        counts.append(
            DayCount(day, found.succeeded, found.failed, found.cancelled)
            if found
            else DayCount(day, 0, 0, 0)
        )
    failed = RunFilters(statuses=(RunStatus.FAILED, RunStatus.TIMED_OUT), since=since)
    return Dashboard(
        days=days,
        metrics=metrics,
        chart=bar_chart(counts),
        recent=list_runs(access, RunFilters(), limit=RECENT),
        pending=_pending(access, list_runs(access, failed, limit=FAILURES)),
        has_workflows=bool(list_workflows(access.workspace.id)),
    )
