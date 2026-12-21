from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from cauce.shared.interface import health, pages

urlpatterns = [
    path("health/live", health.live, name="health-live"),
    path("health/ready", health.ready, name="health-ready"),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/v1/", include([])),
    path("dev/componentes/", pages.catalog, name="dev-catalog"),
    path("", pages.home, name="home"),
]

if settings.DEBUG:
    urlpatterns += [path("admin/", admin.site.urls)]
