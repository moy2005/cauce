from django.urls import include, path

from cauce.workspaces.interface import api_views, views

app_name = "workspaces"

workspace_patterns = [
    path("", views.overview, name="overview"),
    path("ajustes/", views.settings_page, name="settings"),
    path("ajustes/borrar/", views.delete, name="delete"),
    path("miembros/", views.member_list, name="members"),
    path("miembros/invitar/", views.invite, name="invite"),
    path("miembros/<uuid:user_id>/rol/", views.change_role, name="change_role"),
    path("miembros/<uuid:user_id>/quitar/", views.remove_member, name="remove_member"),
    path(
        "invitaciones/<uuid:invitation_id>/revocar/",
        views.revoke_invitation,
        name="revoke_invitation",
    ),
    path("salir/", views.leave, name="leave"),
    path("tokens/", views.token_list, name="tokens"),
    path("tokens/<uuid:token_id>/revocar/", views.revoke_token, name="revoke_token"),
    path("bitacora/", views.audit_log, name="audit"),
]

urlpatterns = [
    path("espacios/", views.workspace_list, name="list"),
    path("invitacion/<slug:token>/", views.invitation, name="invitation"),
    path("e/<slug:slug>/", include(workspace_patterns)),
]

api_urlpatterns = [
    path("token/", api_views.CurrentTokenView.as_view(), name="api-token"),
    path("members/", api_views.MemberListView.as_view(), name="api-members"),
    path("audit-events/", api_views.AuditEventListView.as_view(), name="api-audit-events"),
]
