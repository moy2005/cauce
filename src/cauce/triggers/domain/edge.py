"""Mensajes firmados entre Django y el buzón de Cloudflare (ADR 0008).

Cada mensaje firma su propósito, la hora y todo lo que se va a usar, separado por saltos de
línea. Así una firma de «despertar» no sirve para entregar un webhook.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime

TOLERANCE_S = 300


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Lo que el buzón necesita saber: a qué hora despertar al servicio y qué webhooks son
    válidos (rechaza los demás sin guardarlos)."""

    next_wake_at: datetime | None
    hooks: tuple[str, ...]

    def as_dict(self, at: datetime) -> dict[str, object]:
        """`at` deja al buzón ignorar un aviso viejo que llegue tarde."""
        wake = int(self.next_wake_at.timestamp()) if self.next_wake_at else None
        return {"at": at.timestamp(), "next_wake_at": wake, "hooks": list(self.hooks)}

    def encode(self, at: datetime) -> bytes:
        return json.dumps(self.as_dict(at)).encode()


def sign(secret: str, purpose: str, timestamp: int, *parts: str, body: bytes = b"") -> str:
    head = "\n".join([purpose, str(timestamp), *parts]) + "\n"
    return hmac.new(secret.encode(), head.encode() + body, hashlib.sha256).hexdigest()


def is_authentic(
    secret: str,
    purpose: str,
    timestamp: str,
    signature: str,
    *parts: str,
    now: datetime,
    body: bytes = b"",
) -> bool:
    if not secret or not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12):
        return False
    expected = sign(secret, purpose, int(timestamp), *parts, body=body)
    if not hmac.compare_digest(expected.encode(), signature.encode("utf-8", "replace")):
        return False
    return abs(now.timestamp() - int(timestamp)) <= TOLERANCE_S
