"""Panel del espacio: ejecuciones recientes, tasa de éxito y fallos."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from cauce.insights.application.dashboard import PERIODS, dashboard
from cauce.plugins.api import PLUGINS
from cauce.workspaces.api import Access, Action, workspace_view


@workspace_view(Action.RUNS_VIEW)
def panel(request: HttpRequest, access: Access) -> HttpResponse:
    raw = request.GET.get("dias", "")
    days = int(raw) if raw.isdecimal() and int(raw) in PERIODS else PERIODS[0]
    found = dashboard(access, days, now=timezone.now())
    context = {
        "access": access,
        "periods": PERIODS,
        "board": found,
        "metrics": found.metrics,
        "plugins": [
            {
                "label": PLUGINS[item.plugin].label if item.plugin in PLUGINS else item.plugin,
                "stats": item,
            }
            for item in found.metrics.plugins
        ],
        "can_edit": access.can(Action.WORKFLOWS_EDIT),
        "can_retry": access.can(Action.RUNS_RETRY),
    }
    return render(request, "insights/dashboard.html", context)
