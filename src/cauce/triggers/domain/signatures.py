"""Firma de webhooks (PLAN.md §8: «webhook falsificado o repetido»).

- **standard:** el estándar abierto Standard Webhooks. Firma `id.fecha.cuerpo`, así que ni el
  id ni la fecha se pueden cambiar: un mensaje capturado no sirve pasados 5 minutos, y
  dentro de ellos se descarta por repetido.
- **github:** la firma de GitHub, que solo cubre el cuerpo. Su id de entrega no va firmado;
  por eso los repetidos se reconocen por la huella del cuerpo.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
from collections.abc import Mapping
from datetime import datetime

from cauce.shared.domain.errors import DomainError
from cauce.triggers.domain.triggers import SignatureMode

TOLERANCE_S = 300
MAX_EVENT_ID = 200
PREFIX = "whsec_"


class SignatureError(DomainError):
    code = "invalid_signature"
    title = "La firma no es válida."
    status = 401


def new_secret() -> str:
    return PREFIX + base64.b64encode(secrets.token_bytes(32)).decode()


def new_public_id() -> str:
    """32 caracteres al azar: no se puede adivinar, pero lo que protege es la firma."""
    return secrets.token_urlsafe(24)


def _key(secret: str) -> bytes:
    return base64.b64decode(secret.removeprefix(PREFIX))


def sign_standard(secret: str, event_id: str, timestamp: int, body: bytes) -> str:
    content = f"{event_id}.{timestamp}.".encode() + body
    digest = hmac.new(_key(secret), content, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def sign_github(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify(
    mode: str, secret: str, headers: Mapping[str, str], body: bytes, received_at: datetime
) -> str:
    """Devuelve el id del evento, ya cubierto por la firma. `headers` en minúsculas.

    `received_at` es la hora en que llegó al buzón: si el servidor dormía, el mensaje pudo
    esperar más de 5 minutos sin que eso lo haga viejo.
    """
    if mode == SignatureMode.GITHUB:
        return _verify_github(secret, headers, body)
    return _verify_standard(secret, headers, body, received_at)


def _verify_standard(
    secret: str, headers: Mapping[str, str], body: bytes, received_at: datetime
) -> str:
    event_id = headers.get("webhook-id", "")
    raw_timestamp = headers.get("webhook-timestamp", "")
    received = headers.get("webhook-signature", "")
    if not (event_id and raw_timestamp and received):
        raise SignatureError(
            "Faltan las cabeceras webhook-id, webhook-timestamp o webhook-signature."
        )
    if len(event_id) > MAX_EVENT_ID or not (event_id.isascii() and event_id.isprintable()):
        raise SignatureError(f"webhook-id admite hasta {MAX_EVENT_ID} caracteres ASCII.")
    if not (raw_timestamp.isascii() and raw_timestamp.isdigit() and len(raw_timestamp) <= 12):
        raise SignatureError("webhook-timestamp debe ser la hora Unix en segundos.")
    timestamp = int(raw_timestamp)
    expected = sign_standard(secret, event_id, timestamp, body)
    # Puede traer varias, separadas por espacios, mientras quien envía cambia de secreto.
    if not any(_same(expected, candidate) for candidate in received.split(" ")[:10]):
        raise SignatureError
    if abs(received_at.timestamp() - timestamp) > TOLERANCE_S:
        raise SignatureError("La firma venció: se aceptan hasta 5 minutos de diferencia.")
    return event_id


def _verify_github(secret: str, headers: Mapping[str, str], body: bytes) -> str:
    received = headers.get("x-hub-signature-256", "")
    if not received:
        raise SignatureError("Falta la cabecera X-Hub-Signature-256.")
    if not _same(sign_github(secret, body), received):
        raise SignatureError
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _same(expected: str, received: str) -> bool:
    return hmac.compare_digest(expected.encode(), received.encode("utf-8", "replace"))


def is_valid_secret(secret: str) -> bool:
    try:
        return secret.startswith(PREFIX) and len(_key(secret)) >= 24
    except (binascii.Error, ValueError):
        return False
