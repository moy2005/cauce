"""Recibir un webhook: comprobar la firma, descartar repetidos y arrancar la ejecución."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from django.db import transaction

from cauce.engine.api import QuotaExceededError, start_run
from cauce.shared.api import DomainError, NotFoundError
from cauce.shared.domain.redaction import remember_secrets, secret_scope
from cauce.triggers.application.ports import Cipher, TriggerStore
from cauce.triggers.domain.signatures import SignatureError, verify
from cauce.triggers.domain.triggers import Receiver, WorkflowInactiveError, secret_context
from cauce.workflows.api import current_version, workflow_info

log = structlog.get_logger("cauce.triggers")

MAX_HEADER = 1000
# Credenciales, firmas y datos del transporte: no llegan a las plantillas ni a la base.
_HIDDEN = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "host",
    "connection",
    "content-length",
    "accept-encoding",
    "webhook-signature",
    "x-hub-signature",
    "x-hub-signature-256",
}
_HIDDEN_PREFIXES = ("cf-", "x-forwarded-", "x-real-", "x-cauce-", "render-", "rndr-")


class InvalidBodyError(DomainError):
    code = "invalid_body"
    title = "El cuerpo no es JSON válido."


@dataclass(frozen=True, slots=True)
class Accepted:
    run_id: UUID | None
    duplicate: bool


def receive(
    public_id: str,
    headers: Mapping[str, str],
    body: bytes,
    *,
    received_at: datetime,
    now: datetime,
    store: TriggerStore,
    cipher: Cipher,
) -> Accepted:
    """`headers` con los nombres en minúsculas; `body`, tal como llegó: es lo que va firmado."""
    receiver = store.receiver(public_id)
    if receiver is None:
        raise NotFoundError
    try:
        with secret_scope():
            context = secret_context(receiver.trigger_id)
            secret = cipher.open(receiver.ciphertext, context).decode()
            remember_secrets([secret])
            event_id = verify(receiver.signature_mode, secret, headers, body, received_at)
        payload = _payload(headers, body)
        return _start(receiver, event_id, payload, headers, body, received_at, store)
    except (
        SignatureError,
        InvalidBodyError,
        WorkflowInactiveError,
        QuotaExceededError,
    ) as rejected:
        store.note_rejection(receiver.trigger_id, rejected.detail, now)
        log.info("webhook_rejected", trigger=str(receiver.trigger_id), code=rejected.code)
        raise


def _start(
    receiver: Receiver,
    event_id: str,
    payload: Any,
    headers: Mapping[str, str],
    body: bytes,
    received_at: datetime,
    store: TriggerStore,
) -> Accepted:
    # Todo o nada: si la ejecución no arranca, el evento no queda registrado y se puede
    # volver a enviar.
    with transaction.atomic():
        digest = hashlib.sha256(body).hexdigest()
        row_id, created = store.register_event(receiver.trigger_id, event_id, digest, received_at)
        if not created:
            return Accepted(None, duplicate=True)
        workflow = workflow_info(receiver.workspace_id, receiver.workflow_id)
        version = current_version(receiver.workspace_id, receiver.workflow_id)
        if workflow is None or workflow.status != "active" or version is None:
            raise WorkflowInactiveError
        data = {
            "body": payload,
            "headers": visible_headers(headers),
            "event_id": event_id,
            "received_at": received_at.isoformat(),
        }
        run_id, _ = start_run(
            version.version_id,
            data,
            idempotency_key=f"webhook:{row_id}",
            trigger_id=receiver.trigger_id,
        )
        store.set_event_run(row_id, run_id)
    return Accepted(run_id, duplicate=False)


def _payload(headers: Mapping[str, str], body: bytes) -> Any:
    """JSON si dice serlo; si no, texto. Un cuerpo vacío es `None`."""
    if not body:
        return None
    kind = headers.get("content-type", "").split(";")[0].strip().lower()
    if kind == "application/json" or kind.endswith("+json"):
        try:
            return json.loads(body)
        except (ValueError, RecursionError) as bad:
            raise InvalidBodyError from bad
    return body.decode("utf-8", "replace")


def visible_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {
        name: value[:MAX_HEADER]
        for name, value in sorted(headers.items())
        if name not in _HIDDEN and not name.startswith(_HIDDEN_PREFIXES)
    }
