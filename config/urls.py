from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from cauce.engine.interface.urls import api_urlpatterns as engine_api
from cauce.shared.interface import health, pages
from cauce.triggers.interface.urls import api_urlpatterns as triggers_api
from cauce.vault.interface.urls import api_urlpatterns as vault_api
from cauce.workflows.interface.urls import api_urlpatterns as workflows_api
from cauce.workspaces.interface.urls import api_urlpatterns

urlpatterns = [
    path("health/live", health.live, name="health-live"),
    path("health/ready", health.ready, name="health-ready"),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/v1/", include(api_urlpatterns)),
    path("api/v1/", include(vault_api)),
    path("api/v1/", include(workflows_api)),
    path("api/v1/", include(engine_api)),
    path("api/v1/", include(triggers_api)),
    path("dev/componentes/", pages.catalog, name="dev-catalog"),
    path("", include("cauce.identity.interface.urls")),
    path("", include("cauce.workspaces.interface.urls")),
    path("", include("cauce.vault.interface.urls")),
    path("", include("cauce.workflows.interface.urls")),
    path("", include("cauce.datastore.interface.urls")),
    path("", include("cauce.engine.interface.urls")),
    path("", include("cauce.triggers.interface.urls")),
    path("", include("cauce.insights.interface.urls")),
    path("", include("cauce.demo.interface.urls")),
    path("", pages.home, name="home"),
]

if settings.DEBUG:
    urlpatterns += [path("admin/", admin.site.urls)]
