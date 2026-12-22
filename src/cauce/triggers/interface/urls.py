from django.urls import URLPattern, URLResolver, include, path

from cauce.triggers.interface import api_views, hooks, views

app_name = "triggers"

workspace_patterns: list[URLPattern | URLResolver] = [
    path("disparadores/", views.trigger_list, name="list"),
    path("disparadores/<uuid:trigger_id>/", views.detail, name="detail"),
    path("disparadores/<uuid:trigger_id>/cambiar/", views.update, name="update"),
    path("disparadores/<uuid:trigger_id>/activar/", views.enable, name="enable"),
    path("disparadores/<uuid:trigger_id>/secreto/", views.rotate_secret, name="rotate-secret"),
    path("disparadores/<uuid:trigger_id>/borrar/", views.delete, name="delete"),
    path("flujos/<uuid:workflow_id>/disparadores/webhook/", views.new_webhook, name="new-webhook"),
    path("flujos/<uuid:workflow_id>/disparadores/horario/", views.new_cron, name="new-cron"),
    path("flujos/<uuid:workflow_id>/ejecutar/", views.run, name="run"),
]

urlpatterns = [
    path("e/<slug:slug>/", include(workspace_patterns)),
    path("h/<str:public_id>", hooks.webhook, name="webhook"),
    path("edge/wake", hooks.wake, name="wake"),
]

api_urlpatterns = [
    path(
        "workflows/<uuid:workflow_id>/triggers/",
        api_views.TriggerListView.as_view(),
        name="api-triggers",
    ),
    path("triggers/<uuid:trigger_id>/", api_views.TriggerView.as_view(), name="api-trigger"),
    path(
        "triggers/<uuid:trigger_id>/rotate-secret/",
        api_views.RotateSecretView.as_view(),
        name="api-trigger-rotate",
    ),
    path("workflows/<uuid:workflow_id>/runs/", api_views.RunListView.as_view(), name="api-runs"),
    path("runs/<uuid:run_id>/", api_views.RunView.as_view(), name="api-run"),
]
