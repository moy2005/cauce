"""Clasificación de respuestas HTTP en errores tipados (PLAN.md §5, reintentos)."""

from cauce.plugins.domain.contract import HttpResponse, PermanentError, TransientError

RETRYABLE = {408, 425, 429, 500, 502, 503, 504}


def _retry_after(response: HttpResponse) -> float | None:
    value = response.headers.get("retry-after", "")
    return float(value) if value.isdigit() else None


def check(response: HttpResponse, service: str) -> HttpResponse:
    """Devuelve la respuesta si es 2xx; si no, lanza el error que corresponde."""
    status = response.status
    if 200 <= status < 300:
        return response
    detail = response.text[:300]
    if status in RETRYABLE:
        raise TransientError(
            f"{service} respondió {status}; se puede reintentar.",
            code=f"http_{status}",
            retry_after=_retry_after(response),
        )
    if status in {401, 403}:
        raise PermanentError(
            f"{service} rechazó la credencial ({status}). Revísala o reemplázala.",
            code=f"http_{status}",
        )
    raise PermanentError(f"{service} respondió {status}: {detail}", code=f"http_{status}")
