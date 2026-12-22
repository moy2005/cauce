from django.urls import URLPattern, URLResolver, include, path

from cauce.engine.interface import api_views, views

app_name = "engine"

workspace_patterns: list[URLPattern | URLResolver] = [
    path("ejecuciones/", views.run_list, name="runs"),
    path("ejecuciones/<uuid:run_id>/", views.run_detail, name="run"),
    path("ejecuciones/<uuid:run_id>/vivo/", views.run_live, name="live"),
    path("ejecuciones/<uuid:run_id>/cancelar/", views.cancel, name="cancel"),
    path("ejecuciones/<uuid:run_id>/reintentar/", views.retry, name="retry"),
]

urlpatterns = [path("e/<slug:slug>/", include(workspace_patterns))]

api_urlpatterns = [
    path(
        "workflows/<uuid:workflow_id>/runs/",
        api_views.WorkflowRunsView.as_view(),
        name="api-workflow-runs",
    ),
    path("runs/", api_views.RunListView.as_view(), name="api-runs"),
    path("runs/<uuid:run_id>/", api_views.RunView.as_view(), name="api-run"),
    path("runs/<uuid:run_id>/cancel/", api_views.CancelView.as_view(), name="api-run-cancel"),
    path("runs/<uuid:run_id>/retry/", api_views.RetryView.as_view(), name="api-run-retry"),
]
