"""Abrir la sesión de una cuenta ya comprobada, y la casilla de Turnstile en las páginas."""

from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse

from cauce.identity.infrastructure import turnstile
from cauce.identity.infrastructure.models import User
from cauce.identity.interface import deps
from cauce.shared.interface.request_meta import client_ip
from cauce.shared.interface.security import allow_sources


def start_session(
    request: HttpRequest, user_id: UUID, *, lifetime: timedelta | None = None
) -> None:
    login(request, User.objects.get(id=user_id), backend=settings.AUTHENTICATION_BACKENDS[0])
    if lifetime is not None:
        request.session.set_expiry(lifetime)


def is_human(request: HttpRequest) -> bool:
    return deps.is_human(request.POST.get(turnstile.FIELD, ""), client_ip(request))


def allow_turnstile(response: HttpResponse) -> HttpResponse:
    if settings.TURNSTILE_SITE_KEY:
        allow_sources(response, script_src=turnstile.ORIGIN, frame_src=turnstile.ORIGIN)
    return response
