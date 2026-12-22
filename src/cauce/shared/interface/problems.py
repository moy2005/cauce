"""Errores de la API como Problem Details (RFC 9457), con código estable."""

from typing import Any

import structlog
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from cauce.shared.domain.errors import DomainError
from cauce.shared.interface.database_errors import translate

CONTENT_TYPE = "application/problem+json"
logger = structlog.get_logger(__name__)

_DRF_CODES: dict[type[exceptions.APIException], str] = {
    exceptions.ValidationError: "validation_error",
    exceptions.NotAuthenticated: "not_authenticated",
    exceptions.AuthenticationFailed: "authentication_failed",
    exceptions.PermissionDenied: "permission_denied",
    exceptions.NotFound: "not_found",
    exceptions.MethodNotAllowed: "method_not_allowed",
    exceptions.Throttled: "throttled",
}


# Los textos de DRF en español no se entienden; estos reemplazan a los que se ven más.
_TITLES: dict[type[exceptions.APIException], str] = {
    exceptions.Throttled: "Demasiadas peticiones. Espera un momento e inténtalo de nuevo.",
}


def problem(
    *,
    code: str,
    title: str,
    http_status: int,
    request: Any,
    detail: Any = None,
    extra: dict[str, Any] | None = None,
) -> Response:
    body: dict[str, Any] = {
        "type": f"urn:cauce:error:{code}",
        "title": title,
        "status": http_status,
        "code": code,
        "instance": getattr(request, "path", None),
        "request_id": getattr(request, "request_id", None),
    }
    if detail is not None:
        body["detail"] = detail
    body.update(extra or {})
    return Response(body, status=http_status, content_type=CONTENT_TYPE)


def problem_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    request = context.get("request")
    exc = translate(exc) or exc
    if isinstance(exc, DomainError):
        return problem(
            code=exc.code,
            title=exc.title,
            http_status=exc.status,
            request=request,
            detail=exc.detail,
            extra=exc.extra(),
        )

    response = exception_handler(exc, context)
    if response is not None and isinstance(exc, exceptions.APIException):
        code = _DRF_CODES.get(type(exc), "request_error")
        detail = response.data if isinstance(exc, exceptions.ValidationError) else None
        problem_response = problem(
            code=code,
            title=_TITLES.get(type(exc), str(exc.default_detail)),
            http_status=response.status_code,
            request=request,
            detail=detail,
        )
        for header in ("WWW-Authenticate", "Retry-After", "Allow"):
            if header in response:
                problem_response[header] = response[header]
        return problem_response

    logger.exception("unhandled_error", path=getattr(request, "path", None))
    return problem(
        code="internal_error",
        title="Ocurrió un error inesperado. Comparte el código de seguimiento con soporte.",
        http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        request=request,
    )
