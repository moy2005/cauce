from django.urls import include, path

from cauce.vault.interface import api_views, views

app_name = "vault"

workspace_patterns = [
    path("credenciales/", views.credential_list, name="credentials"),
    path("credenciales/nueva/", views.new_credential, name="new"),
    path("credenciales/recifrar/", views.reseal, name="reseal"),
    path(
        "credenciales/<uuid:credential_id>/reemplazar/",
        views.replace_credential,
        name="replace",
    ),
    path("credenciales/<uuid:credential_id>/borrar/", views.delete_credential, name="delete"),
]

urlpatterns = [path("e/<slug:slug>/", include(workspace_patterns))]

api_urlpatterns = [
    path("credentials/", api_views.CredentialListView.as_view(), name="api-credentials"),
    path(
        "credentials/<uuid:credential_id>/",
        api_views.CredentialDetailView.as_view(),
        name="api-credential",
    ),
]
