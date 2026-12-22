"""Entradas de máquinas: webhooks y el despertar del buzón. Sin sesión ni CSRF: las protege
la firma. Responden JSON corto."""

import re
from datetime import UTC, datetime

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from cauce.engine.api import InputTooLargeError, reconcile
from cauce.shared.api import DomainError
from cauce.triggers.application.edge import snapshot
from cauce.triggers.application.webhooks import receive
from cauce.triggers.domain.edge import is_authentic
from cauce.triggers.interface import deps

MAX_BODY = 256 * 1024
_MILLIS = re.compile(r"^\d{1,15}$", re.ASCII)


class EdgeSignatureError(DomainError):
    """403 y no 401: el buzón conserva el mensaje y reintenta, porque lo que está mal es la
    configuración, no el webhook."""

    code = "invalid_edge_signature"
    title = "La firma del buzón no es válida."
    status = 403


def _reply(data: dict[str, object], status: int = 200) -> JsonResponse:
    """La cabecera le dice al buzón que contestó Django y no Render mientras arranca."""
    return JsonResponse(data, status=status, headers={"x-cauce": "1"})


def _problem(error: DomainError) -> JsonResponse:
    return _reply(
        {"code": error.code, "title": error.title, "detail": error.detail}, status=error.status
    )


def _read(request: HttpRequest) -> bytes:
    """Lee como mucho el límite: un cuerpo enorme no llega a la memoria."""
    body = request.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise InputTooLargeError
    return body


def _received_at(request: HttpRequest, public_id: str, body: bytes, now: datetime) -> datetime:
    """La hora en que llegó. Solo se le cree al buzón si su firma es válida."""
    headers = request.headers
    if "x-cauce-edge-signature" not in headers:
        return now
    received = headers.get("x-cauce-edge-received", "")
    if not _MILLIS.match(received) or not is_authentic(
        settings.EDGE_SECRET,
        "deliver",
        headers.get("x-cauce-edge-timestamp", ""),
        headers["x-cauce-edge-signature"],
        public_id,
        received,
        now=now,
        body=body,
    ):
        raise EdgeSignatureError
    return min(datetime.fromtimestamp(int(received) / 1000, UTC), now)


@csrf_exempt  # nosemgrep: no-csrf-exempt - se autentica con una firma, no con cookies
@never_cache
@require_POST
def webhook(request: HttpRequest, public_id: str) -> JsonResponse:
    now = timezone.now()
    try:
        body = _read(request)
        accepted = receive(
            public_id,
            {name.lower(): value for name, value in request.headers.items()},
            body,
            received_at=_received_at(request, public_id, body, now),
            now=now,
            store=deps.store,
            cipher=deps.cipher(),
        )
    except DomainError as error:
        return _problem(error)
    if accepted.duplicate:
        return _reply({"status": "duplicate"})
    return _reply({"status": "accepted", "run_id": str(accepted.run_id)}, status=202)


@csrf_exempt  # nosemgrep: no-csrf-exempt - se autentica con una firma, no con cookies
@never_cache
@require_POST
def wake(request: HttpRequest) -> JsonResponse:
    """El buzón llama a la hora acordada: poner al día lo pendiente y decirle la próxima."""
    headers = request.headers
    if not is_authentic(
        settings.EDGE_SECRET,
        "wake",
        headers.get("x-cauce-edge-timestamp", ""),
        headers.get("x-cauce-edge-signature", ""),
        now=timezone.now(),
    ):
        return _problem(EdgeSignatureError())
    reconcile()
    return _reply(snapshot(deps.store).as_dict(timezone.now()))
