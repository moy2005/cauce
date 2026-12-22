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

PERIODS = (7, 30)  # las ejecuciones se guardan 30 días
RECENT = 8
FAILURES = 5


@dataclass(frozen=True, slots=True)
class Dashboard:
    days: int
    metrics: RunMetrics
    chart: Chart
    recent: list[RunSummary]
    failures: list[RunSummary]
    has_workflows: bool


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
        failures=list_runs(access, failed, limit=FAILURES),
        has_workflows=bool(list_workflows(access.workspace.id)),
    )
