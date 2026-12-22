"""Autenticación de la API con tokens de espacio: `Authorization: Bearer cau_…`."""

from typing import Any

from django.conf import settings
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, exceptions, permissions
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from cauce.identity.api import get_account
from cauce.workspaces.application.tokens import TokenAccess, authenticate_token
from cauce.workspaces.domain.policy import Action
from cauce.workspaces.interface import deps


class TokenUser:
    """Usuario de DRF detrás de un token: quien lo creó, con los límites del token."""

    is_authenticated = True
    is_anonymous = False

    def __init__(self, token: TokenAccess) -> None:
        self.pk = token.access.user_id
        self.token = token


class ApiTokenAuthentication(authentication.BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request: Request) -> tuple[TokenUser, TokenAccess] | None:
        header = authentication.get_authorization_header(request).decode(errors="ignore")
        scheme, _, raw = header.partition(" ")
        if scheme != self.keyword or not raw:
            return None
        token = authenticate_token(raw.strip(), now=timezone.now(), store=deps.store)
        if token is None or get_account(token.access.user_id) is None:
            raise exceptions.AuthenticationFailed("El token no es válido, venció o se revocó.")
        return TokenUser(token), token

    def authenticate_header(self, request: Request) -> str:  # noqa: ARG002
        return self.keyword


class HasTokenScope(permissions.BasePermission):
    """Exige el alcance de la vista (`required_scope`), sin pasar del rol de quien creó el token."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        token: Any = request.auth
        scope_for = getattr(view, "scope_for", None)
        scope: Action | None = (
            scope_for(request.method) if scope_for else getattr(view, "required_scope", None)
        )
        if not isinstance(token, TokenAccess):
            return False
        return scope is None or token.allows(scope)


class TokenRateThrottle(SimpleRateThrottle):
    """Peticiones por minuto de cada token. Cuenta en la memoria del proceso: con varios
    procesos el tope real se multiplica, y basta para frenar un programa descontrolado."""

    scope = "token"

    def get_rate(self) -> str:
        return f"{settings.API_REQUESTS_PER_MINUTE}/min"

    def get_cache_key(self, request: Request, view: APIView) -> str | None:  # noqa: ARG002
        token: Any = request.auth
        return f"throttle:token:{token.token.id}" if isinstance(token, TokenAccess) else None


class ApiTokenScheme(OpenApiAuthenticationExtension):  # type: ignore[no-untyped-call]
    """Documenta en OpenAPI cómo se autentica la API (drf-spectacular la registra sola)."""

    target_class = ApiTokenAuthentication
    name = "tokenDeEspacio"

    def get_security_definition(self, auto_schema: Any) -> dict[str, str]:  # noqa: ARG002
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "cau_<prefijo>_<secreto>",
            "description": "Token de API de un espacio. Se crea en «Tokens de API».",
        }
