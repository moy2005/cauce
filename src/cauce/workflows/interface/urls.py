from django.urls import URLPattern, URLResolver, include, path

from cauce.workflows.interface import api_views, views

app_name = "workflows"

flow_patterns: list[URLPattern | URLResolver] = [
    path("", views.editor, name="editor"),
    path("pasos/nuevo/", views.new_node, name="new-node"),
    path("pasos/<slug:key>/", views.edit_node, name="node"),
    path("pasos/<slug:key>/borrar/", views.delete_node, name="delete-node"),
    path("conexiones/nueva/", views.new_edge, name="new-edge"),
    path("conexiones/borrar/", views.delete_edge, name="delete-edge"),
    path("publicar/", views.publish, name="publish"),
    path("descartar/", views.discard_draft, name="discard"),
    path("versiones/", views.versions, name="versions"),
    path("versiones/<int:number>/", views.version_detail, name="version"),
    path("renombrar/", views.rename, name="rename"),
    path("archivar/", views.archive, name="archive"),
    path("pausar/", views.pause, name="pause"),
    path("borrar/", views.delete, name="delete"),
]

workspace_patterns: list[URLPattern | URLResolver] = [
    path("flujos/", views.workflow_list, name="list"),
    path("flujos/nuevo/", views.new_workflow, name="new"),
    path("flujos/ejemplos/<slug:example>/", views.use_example, name="example"),
    path("flujos/<uuid:workflow_id>/", include(flow_patterns)),
]

urlpatterns = [path("e/<slug:slug>/", include(workspace_patterns))]

api_urlpatterns = [
    path("workflows/", api_views.WorkflowListView.as_view(), name="api-workflows"),
    path(
        "workflows/<uuid:workflow_id>/",
        api_views.WorkflowDetailView.as_view(),
        name="api-workflow",
    ),
    path(
        "workflows/<uuid:workflow_id>/draft/",
        api_views.DraftView.as_view(),
        name="api-workflow-draft",
    ),
    path(
        "workflows/<uuid:workflow_id>/publish/",
        api_views.PublishView.as_view(),
        name="api-workflow-publish",
    ),
    path(
        "workflows/<uuid:workflow_id>/versions/",
        api_views.VersionListView.as_view(),
        name="api-workflow-versions",
    ),
    path(
        "workflows/<uuid:workflow_id>/versions/<int:number>/",
        api_views.VersionDetailView.as_view(),
        name="api-workflow-version",
    ),
]
