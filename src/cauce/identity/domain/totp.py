"""Códigos de un solo uso basados en tiempo (TOTP, RFC 6238), como Google Authenticator.

Implementación propia y corta para no sumar una dependencia: HMAC-SHA1, 6 dígitos y
pasos de 30 segundos, lo que usan todas las apps de autenticación.
"""

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote, urlencode

DIGITS = 6
STEP_SECONDS = 30
# Se acepta el paso anterior y el siguiente por relojes desfasados.
DRIFT_STEPS = 1


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, now: float, *, after_step: int | None) -> int | None:
    """Devuelve el paso que coincide, o None.

    `after_step` es el último paso ya usado: un código no sirve dos veces.
    """
    code = "".join(c for c in code if c.isdigit())
    if len(code) != DIGITS:
        return None
    current = int(now // STEP_SECONDS)
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        if after_step is not None and step <= after_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def provisioning_uri(secret: str, *, account: str, issuer: str) -> str:
    label = quote(f"{issuer}:{account}")
    query = urlencode(
        {"secret": secret, "issuer": issuer, "digits": DIGITS, "period": STEP_SECONDS}
    )
    return f"otpauth://totp/{label}?{query}"
