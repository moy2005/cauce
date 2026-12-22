from django.urls import URLPattern, URLResolver, include, path

from cauce.insights.interface import views

app_name = "insights"

workspace_patterns: list[URLPattern | URLResolver] = [
    path("panel/", views.panel, name="dashboard"),
]

urlpatterns = [path("e/<slug:slug>/", include(workspace_patterns))]
