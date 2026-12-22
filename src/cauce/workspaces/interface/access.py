"""Decorador de las vistas de un espacio: resuelve el espacio de la URL y aplica la política."""

from collections.abc import Callable
from functools import wraps
from typing import Any, Concatenate
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from cauce.shared.domain.errors import NotFoundError
from cauce.shared.interface.database_errors import translate
from cauce.workspaces.application.access import get_access
from cauce.workspaces.domain.policy import Action
from cauce.workspaces.domain.workspaces import Access
from cauce.workspaces.interface import deps

type WorkspaceView[**P] = Callable[Concatenate[HttpRequest, Access, P], HttpResponse]
type BoundView = Callable[..., HttpResponse]

# Atributos que la prueba de autorización lee en cada vista de espacio.
REQUIRED_ACTION = "required_action"
ALLOWED_METHODS = "allowed_methods"


def workspace_view[**P](
    action: Action, *, methods: tuple[str, ...] = ("GET",)
) -> Callable[[WorkspaceView[P]], BoundView]:
    """No miembro → 404 (no se revela que el espacio existe). Miembro sin permiso → 403."""

    def decorator(view: WorkspaceView[P]) -> BoundView:
        @wraps(view)
        def wrapper(
            request: HttpRequest, slug: str, *args: P.args, **kwargs: P.kwargs
        ) -> HttpResponse:
            try:
                access = get_access(slug, UUID(str(request.user.pk)), store=deps.store)
            except NotFoundError as missing:
                raise Http404 from missing
            if not access.can(action):
                raise PermissionDenied
            request.workspace_access = access  # type: ignore[attr-defined]
            try:
                return view(request, access, *args, **kwargs)
            except NotFoundError as missing:  # lo borraron entre la consulta y el cambio
                raise Http404 from missing
            except (DatabaseError, UnicodeEncodeError) as error:
                known = translate(error)
                if known is None:
                    raise
                return render(request, f"{known.status}.html", status=known.status)

        guarded: BoundView = login_required(require_http_methods(list(methods))(wrapper))

        @wraps(guarded)
        def bound(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
            if request.headers.get("HX-Request") and not request.user.is_authenticated:
                # Un fragmento no puede mostrar el inicio de sesión: que recargue la página.
                return HttpResponse(headers={"HX-Refresh": "true"})
            return guarded(request, *args, **kwargs)

        setattr(bound, REQUIRED_ACTION, action)
        setattr(bound, ALLOWED_METHODS, methods)
        return bound

    return decorator
