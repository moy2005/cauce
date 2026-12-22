"""Consultas de métricas. En SQL porque los percentiles no existen en el ORM."""

from datetime import date, datetime
from uuid import UUID

from django.db import connection
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from cauce.engine.domain.metrics import DayStats, PluginStats, RunMetrics
from cauce.engine.domain.states import RunStatus, StepStatus
from cauce.engine.infrastructure.models import Run, RunDaily, StepRun

DURATIONS = """
SELECT percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP (
         ORDER BY EXTRACT(EPOCH FROM r.finished_at - r.started_at) * 1000)
FROM run r
JOIN workflow_version v ON v.id = r.version_id
JOIN workflow w ON w.id = v.workflow_id
WHERE w.workspace_id = %s AND r.created_at >= %s AND r.status = 'succeeded'
"""

BY_PLUGIN = """
SELECT n.plugin,
       count(*),
       count(*) FILTER (WHERE a.outcome IN ('retry', 'lost')),
       count(*) FILTER (WHERE a.outcome = 'failed'),
       percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP (ORDER BY a.duration_ms)
FROM step_attempt a
JOIN step_run s ON s.id = a.step_run_id
JOIN run r ON r.id = s.run_id
JOIN workflow_version v ON v.id = r.version_id
JOIN workflow w ON w.id = v.workflow_id
JOIN workflow_node n ON n.version_id = v.id AND n.key = s.node_key
WHERE w.workspace_id = %s AND r.created_at >= %s AND a.outcome <> '' AND n.plugin <> 'trigger'
GROUP BY n.plugin
ORDER BY count(*) DESC, n.plugin
"""

ROLL_UP = """
INSERT INTO run_daily (workflow_id, day, succeeded, failed, cancelled, timed_out)
SELECT v.workflow_id,
       (r.created_at AT TIME ZONE %s)::date,
       count(*) FILTER (WHERE r.status = 'succeeded'),
       count(*) FILTER (WHERE r.status = 'failed'),
       count(*) FILTER (WHERE r.status = 'cancelled'),
       count(*) FILTER (WHERE r.status = 'timed_out')
FROM run r
JOIN workflow_version v ON v.id = r.version_id
WHERE r.id = ANY(%s)
GROUP BY 1, 2
ON CONFLICT (workflow_id, day) DO UPDATE SET
  succeeded = run_daily.succeeded + excluded.succeeded,
  failed = run_daily.failed + excluded.failed,
  cancelled = run_daily.cancelled + excluded.cancelled,
  timed_out = run_daily.timed_out + excluded.timed_out
"""


def roll_up(run_ids: list[UUID]) -> None:
    with connection.cursor() as cursor:
        cursor.execute(ROLL_UP, [timezone.get_default_timezone_name(), run_ids])


def _pair(values: list[float | None] | None) -> tuple[int | None, int | None]:
    low, high = values or (None, None)
    return (
        round(low) if low is not None else None,
        round(high) if high is not None else None,
    )


def _days(workspace_id: UUID, since: datetime) -> list[DayStats]:
    rows = (
        Run.objects.filter(
            version__workflow__workspace_id=workspace_id,
            created_at__gte=since,
            status__in=RunStatus.FINISHED,
        )
        .annotate(day=TruncDate("created_at"))
        .values_list("day", "status")
        .annotate(total=Count("id"))
    )
    found: dict[date, dict[str, int]] = {}
    for day, status, total in rows:
        found.setdefault(day, {})[status] = total
    # Las ya borradas: un espacio puede guardar menos días de los que muestra la gráfica.
    first = timezone.localdate(since)
    for kept in RunDaily.objects.filter(workflow__workspace_id=workspace_id, day__gte=first):
        by = found.setdefault(kept.day, {})
        for status in RunStatus.FINISHED:
            by[status] = by.get(status, 0) + getattr(kept, status)
    return [
        DayStats(
            day=day,
            succeeded=by.get(RunStatus.SUCCEEDED, 0),
            failed=by.get(RunStatus.FAILED, 0) + by.get(RunStatus.TIMED_OUT, 0),
            cancelled=by.get(RunStatus.CANCELLED, 0),
        )
        for day, by in sorted(found.items())
    ]


def _all_time(workspace_id: UUID) -> int:
    kept = RunDaily.objects.filter(workflow__workspace_id=workspace_id).aggregate(
        total=Sum("succeeded") + Sum("failed") + Sum("cancelled") + Sum("timed_out")
    )["total"]
    live = Run.objects.filter(
        version__workflow__workspace_id=workspace_id, status__in=RunStatus.FINISHED
    ).count()
    return (kept or 0) + live


def run_metrics(workspace_id: UUID, since: datetime) -> RunMetrics:
    scope: list[UUID | datetime] = [workspace_id, since]
    with connection.cursor() as cursor:
        cursor.execute(DURATIONS, scope)
        row = cursor.fetchone()
        p50, p95 = _pair(row[0] if row else None)
        cursor.execute(BY_PLUGIN, scope)
        plugins = [
            PluginStats(plugin, attempts, retries, failures, *_pair(percentiles))
            for plugin, attempts, retries, failures, percentiles in cursor.fetchall()
        ]
    return RunMetrics(
        days=_days(workspace_id, since),
        plugins=plugins,
        p50_ms=p50,
        p95_ms=p95,
        active_runs=Run.objects.filter(
            version__workflow__workspace_id=workspace_id, status__in=RunStatus.ACTIVE
        ).count(),
        queued_steps=StepRun.objects.filter(
            run__version__workflow__workspace_id=workspace_id,
            status__in=[StepStatus.QUEUED, StepStatus.RETRYING],
        ).count(),
        all_time=_all_time(workspace_id),
    )
