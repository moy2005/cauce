"""Cabeceras de seguridad que Django 5.2 no trae: CSP, permisos del navegador y caché.

La política no permite nada en línea ni de otros sitios. Una vista que necesite un origen
externo (Turnstile en el registro) lo pide con `allow_sources`, solo para su respuesta.
"""

from collections.abc import Callable, Mapping

from django.http import HttpRequest, HttpResponse

POLICY: Mapping[str, str] = {
    "default-src": "'none'",
    "script-src": "'self'",
    "style-src": "'self'",
    "img-src": "'self' data:",
    "font-src": "'self'",
    "connect-src": "'self'",
    "manifest-src": "'self'",
    "form-action": "'self'",
    "base-uri": "'none'",
    "frame-ancestors": "'none'",
}
PERMISSIONS = "camera=(), geolocation=(), microphone=(), payment=(), usb=(), browsing-topics=()"
_EXTRA = "_csp_sources"


def content_security_policy(extra: Mapping[str, str] | None = None) -> str:
    directives = dict(POLICY)
    for name, source in (extra or {}).items():
        directives[name] = f"{directives.get(name, '')} {source}".strip()
    return "; ".join(f"{name} {value}" for name, value in directives.items())


def allow_sources(response: HttpResponse, **sources: str) -> HttpResponse:
    """`allow_sources(response, script_src="https://…")`: agrega orígenes a esta respuesta."""
    setattr(response, _EXTRA, {name.replace("_", "-"): url for name, url in sources.items()})
    return response


class SecurityHeadersMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response.headers.setdefault(
            "Content-Security-Policy", content_security_policy(getattr(response, _EXTRA, None))
        )
        response.headers.setdefault("Permissions-Policy", PERMISSIONS)
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        # Lo que genera Django es de una persona: ni el navegador ni un proxy lo guardan. Los
        # archivos estáticos ya traen su propia regla.
        response.headers.setdefault("Cache-Control", "private, no-store")
        return response
