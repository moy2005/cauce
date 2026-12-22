"""Vistas de espacios, miembros, invitaciones, tokens y bitácora.

Solo traducen: validan la entrada, llaman al caso de uso y responden.
"""

from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cauce.audit.api import list_events
from cauce.identity.api import accounts_by_id, get_account
from cauce.shared.domain.errors import DomainError, NotFoundError
from cauce.shared.interface.request_meta import client_ip
from cauce.workspaces.application import invitations, members, tokens, workspaces
from cauce.workspaces.domain.errors import TooManyWorkspacesError
from cauce.workspaces.domain.policy import PERMISSIONS, TOKEN_SCOPES, Action, Role
from cauce.workspaces.domain.workspaces import Access
from cauce.workspaces.interface import deps
from cauce.workspaces.interface.access import workspace_view
from cauce.workspaces.interface.forms import (
    DeleteWorkspaceForm,
    InviteForm,
    RoleForm,
    SettingsForm,
    TokenForm,
    WorkspaceForm,
)
from cauce.workspaces.interface.labels import ACTION_LABELS, describe

NEW_SECRET_KEY = "_new_secret"  # noqa: S105 - nombre de la llave de sesión
AUDIT_PAGE = 50


def _now() -> datetime:
    return timezone.now()


def _user_id(request: HttpRequest) -> UUID:
    return UUID(str(request.user.pk))


def _go(name: str, access: Access) -> HttpResponse:
    return redirect(reverse(f"workspaces:{name}", kwargs={"slug": access.workspace.slug}))


def _fail(request: HttpRequest, error: DomainError) -> None:
    if isinstance(error, NotFoundError):
        raise Http404 from error
    messages.error(request, error.detail)


# Espacios


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def workspace_list(request: HttpRequest) -> HttpResponse:
    form = WorkspaceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            workspace = workspaces.create_workspace(
                form.cleaned_data["name"],
                user_id=_user_id(request),
                ip=client_ip(request),
                now=_now(),
                store=deps.store,
            )
        except TooManyWorkspacesError as error:
            form.add_error("name", error.detail)
        else:
            return redirect(reverse("insights:dashboard", kwargs={"slug": workspace.slug}))
    context = {
        "form": form,
        "account": get_account(_user_id(request)),
        "workspaces": workspaces.my_workspaces(_user_id(request), store=deps.store),
    }
    return render(request, "workspaces/list.html", context, status=422 if form.errors else 200)


@workspace_view(Action.WORKSPACE_VIEW)
def overview(request: HttpRequest, access: Access) -> HttpResponse:
    permissions = [ACTION_LABELS[action] for action in Action if access.can(action)]
    return render(
        request, "workspaces/overview.html", {"access": access, "permissions": permissions}
    )


@workspace_view(Action.WORKSPACE_RENAME, methods=("GET", "POST"))
def settings_page(request: HttpRequest, access: Access) -> HttpResponse:
    space = access.workspace
    initial = {"name": space.name, "retention": str(space.retention_days)}
    form = SettingsForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        ip, data = client_ip(request), form.cleaned_data
        workspaces.rename_workspace(access, data["name"], ip=ip, store=deps.store)
        workspaces.change_retention(access, data["retention"], ip=ip, store=deps.store)
        messages.success(request, "Guardamos los ajustes.")
        return _go("settings", access)
    context = {"access": access, "form": form, "delete_form": DeleteWorkspaceForm()}
    return render(request, "workspaces/settings.html", context, status=422 if form.errors else 200)


@workspace_view(Action.WORKSPACE_DELETE, methods=("POST",))
def delete(request: HttpRequest, access: Access) -> HttpResponse:
    form = DeleteWorkspaceForm(request.POST)
    try:
        workspaces.delete_workspace(
            access,
            form.data.get("confirmation", ""),
            ip=client_ip(request),
            store=deps.store,
        )
    except DomainError as error:
        _fail(request, error)
        return _go("settings", access)
    messages.success(request, f"Borramos el espacio «{access.workspace.name}».")
    return redirect("workspaces:list")


# Miembros e invitaciones


@workspace_view(Action.MEMBERS_VIEW)
def member_list(request: HttpRequest, access: Access) -> HttpResponse:
    can_manage = access.can(Action.MEMBERS_MANAGE)
    context = {
        "access": access,
        "members": members.list_members(access, store=deps.store),
        "can_manage": can_manage,
        "invitations": (
            invitations.open_invitations(access, now=_now(), store=deps.store) if can_manage else []
        ),
        "invite_form": InviteForm(),
        "roles": [(role.value, role.label) for role in Role],
        "matrix": [
            (ACTION_LABELS[action], [action in PERMISSIONS[role] for role in Role])
            for action in Action
        ],
        "new_link": request.session.pop(NEW_SECRET_KEY, None),
    }
    return render(request, "workspaces/members.html", context)


@workspace_view(Action.MEMBERS_MANAGE, methods=("POST",))
def invite(request: HttpRequest, access: Access) -> HttpResponse:
    form = InviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe un correo válido y elige un rol.")
        return _go("members", access)
    try:
        link = invitations.invite(
            access,
            form.cleaned_data["email"],
            Role(form.cleaned_data["role"]),
            ip=client_ip(request),
            now=_now(),
            store=deps.store,
            mailer=deps.mailer,
            link_for=lambda token: request.build_absolute_uri(
                reverse("workspaces:invitation", kwargs={"token": token})
            ),
            require_verified=settings.EMAIL_ENABLED,
        )
    except DomainError as error:
        _fail(request, error)
    else:
        request.session[NEW_SECRET_KEY] = link
        email = form.cleaned_data["email"]
        messages.success(
            request,
            f"Enviamos la invitación a {email}."
            if settings.EMAIL_ENABLED
            else f"Creamos la invitación para {email}. Compártele el enlace.",
        )
    return _go("members", access)


@workspace_view(Action.MEMBERS_MANAGE, methods=("POST",))
def revoke_invitation(request: HttpRequest, access: Access, invitation_id: UUID) -> HttpResponse:
    try:
        invitations.revoke_invitation(
            access, invitation_id, ip=client_ip(request), now=_now(), store=deps.store
        )
    except DomainError as error:
        _fail(request, error)
    else:
        messages.success(request, "Revocamos la invitación.")
    return _go("members", access)


@workspace_view(Action.MEMBERS_MANAGE, methods=("POST",))
def change_role(request: HttpRequest, access: Access, user_id: UUID) -> HttpResponse:
    form = RoleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Elige un rol de la lista.")
        return _go("members", access)
    try:
        members.change_role(
            access,
            user_id,
            Role(form.cleaned_data["role"]),
            ip=client_ip(request),
            store=deps.store,
        )
    except DomainError as error:
        _fail(request, error)
    else:
        messages.success(request, "Guardamos el rol.")
    return _go("members", access)


@workspace_view(Action.MEMBERS_MANAGE, methods=("POST",))
def remove_member(request: HttpRequest, access: Access, user_id: UUID) -> HttpResponse:
    try:
        members.remove_member(access, user_id, ip=client_ip(request), store=deps.store)
    except DomainError as error:
        _fail(request, error)
        return _go("members", access)
    if user_id == access.user_id:
        return redirect("workspaces:list")
    messages.success(request, "Quitamos a esa persona del espacio.")
    return _go("members", access)


@workspace_view(Action.WORKSPACE_VIEW, methods=("POST",))
def leave(request: HttpRequest, access: Access) -> HttpResponse:
    try:
        members.remove_member(access, access.user_id, ip=client_ip(request), store=deps.store)
    except DomainError as error:
        _fail(request, error)
        return _go("overview", access)
    messages.success(request, f"Saliste de «{access.workspace.name}».")
    return redirect("workspaces:list")


@never_cache
@require_http_methods(["GET", "POST"])
def invitation(request: HttpRequest, token: str) -> HttpResponse:
    """Enlace del correo. Hay que entrar (o crear cuenta) con el correo invitado."""
    try:
        found = invitations.preview_invitation(token, now=_now(), store=deps.store)
    except DomainError as invalid:
        return render(request, "workspaces/invitation.html", {"error": invalid.detail}, status=404)
    account = get_account(_user_id(request)) if request.user.is_authenticated else None
    error = ""
    if request.method == "POST" and account is not None:
        try:
            workspace = invitations.accept_invitation(
                token, account, ip=client_ip(request), now=_now(), store=deps.store
            )
        except DomainError as failure:
            error = failure.detail
        else:
            messages.success(request, f"Ya eres miembro de «{workspace.name}».")
            return redirect(reverse("insights:dashboard", kwargs={"slug": workspace.slug}))
    context = {"invitation": found, "account": account, "error": error, "next": request.path}
    return render(request, "workspaces/invitation.html", context, status=422 if error else 200)


# Tokens de API


@workspace_view(Action.TOKENS_MANAGE, methods=("GET", "POST"))
def token_list(request: HttpRequest, access: Access) -> HttpResponse:
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            raw, _ = tokens.create_token(
                access,
                form.cleaned_data["name"],
                [Action(scope) for scope in form.cleaned_data["scopes"]],
                form.cleaned_data["days"],
                ip=client_ip(request),
                now=_now(),
                store=deps.store,
            )
        except DomainError as error:
            _fail(request, error)
        else:
            request.session[NEW_SECRET_KEY] = raw
            return _go("tokens", access)
    scopes = [(s.value, ACTION_LABELS[s]) for s in TOKEN_SCOPES if access.can(s)]
    context = {
        "access": access,
        "form": form,
        "tokens": tokens.list_tokens(access, now=_now(), store=deps.store),
        "scopes": scopes,
        "labels": ACTION_LABELS,
        "new_token": request.session.pop(NEW_SECRET_KEY, None),
    }
    return render(request, "workspaces/tokens.html", context, status=422 if form.errors else 200)


@workspace_view(Action.TOKENS_MANAGE, methods=("POST",))
def revoke_token(request: HttpRequest, access: Access, token_id: UUID) -> HttpResponse:
    try:
        tokens.revoke_token(access, token_id, ip=client_ip(request), now=_now(), store=deps.store)
    except DomainError as error:
        _fail(request, error)
    else:
        messages.success(request, "Revocamos el token. Deja de funcionar de inmediato.")
    return _go("tokens", access)


# Bitácora


@workspace_view(Action.AUDIT_VIEW)
def audit_log(request: HttpRequest, access: Access) -> HttpResponse:
    try:
        before = UUID(request.GET["antes"]) if "antes" in request.GET else None
    except ValueError as invalid:
        raise Http404 from invalid
    events = list_events(access.workspace.id, limit=AUDIT_PAGE + 1, before=before)
    has_more = len(events) > AUDIT_PAGE
    events = events[:AUDIT_PAGE]
    people = accounts_by_id(e.actor_id for e in events if e.actor_id)
    rows = [
        {
            "event": event,
            "actor": people[event.actor_id].full_name
            if event.actor_id in people
            else "Cuenta eliminada",
            "text": describe(event.action, event.metadata),
        }
        for event in events
    ]
    context = {"access": access, "rows": rows, "next_before": events[-1].id if has_more else None}
    return render(request, "workspaces/audit.html", context)
