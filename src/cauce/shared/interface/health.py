"""Salud del servicio. `live`: el proceso responde. `ready`: puede atender peticiones."""

import time
from collections.abc import Callable

import redis
import structlog
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from cauce.shared.infrastructure import mail

logger = structlog.get_logger(__name__)


@require_GET
@never_cache
def live(_request: HttpRequest) -> JsonResponse:
    """Sin tocar la base. La versión confirma qué cambio está publicado."""
    return JsonResponse({"status": "ok", "release": settings.RELEASE})


def _check_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _check_broker() -> None:
    url: str = settings.CELERY_BROKER_URL
    if settings.DISPATCHER == "celery" and url.startswith(("redis://", "rediss://")):
        redis.Redis.from_url(url, socket_timeout=2).ping()


def _mail() -> str:
    if not settings.EMAIL_ENABLED:
        return "off"
    return f"error: {mail.last_failure}" if mail.last_failure else "ok"


CHECKS: tuple[tuple[str, Callable[[], None]], ...] = (
    ("database", _check_database),
    ("broker", _check_broker),
)


@require_GET
@never_cache
def ready(_request: HttpRequest) -> JsonResponse:
    checks: dict[str, str] = {}
    for name, check in CHECKS:
        start = time.perf_counter()
        try:
            check()
        except Exception:
            logger.warning("health_check_failed", check=name, exc_info=True)
            checks[name] = "error"
        else:
            checks[name] = f"ok ({(time.perf_counter() - start) * 1000:.0f} ms)"
    healthy = all(value.startswith("ok") for value in checks.values())
    checks["mail"] = _mail()  # no impide atender: solo se informa
    return JsonResponse(
        {"status": "ok" if healthy else "error", "checks": checks},
        status=200 if healthy else 503,
    )
