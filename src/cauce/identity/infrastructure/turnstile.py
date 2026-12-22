"""Cloudflare Turnstile: comprueba que quien se registra es una persona (gratis, sin acertijos).

Si Cloudflare no contesta, el registro se rechaza con un mensaje claro: dejar pasar a todos
anularía la protección justo cuando alguien la ataca.
"""

import httpx
import structlog

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
ORIGIN = "https://challenges.cloudflare.com"
FIELD = "cf-turnstile-response"
MAX_TOKEN = 2048

log = structlog.get_logger("cauce.identity")


def is_human(
    secret: str, token: str, ip: str, *, transport: httpx.BaseTransport | None = None
) -> bool:
    if not token or len(token) > MAX_TOKEN:
        return False
    data = {"secret": secret, "response": token}
    if ip:
        data["remoteip"] = ip
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            answer = client.post(VERIFY_URL, data=data).json()
    except (httpx.HTTPError, ValueError) as error:
        log.warning("turnstile_unavailable", error=type(error).__name__)
        return False
    if not isinstance(answer, dict) or answer.get("success") is not True:
        codes = answer.get("error-codes") if isinstance(answer, dict) else None
        log.info("turnstile_rejected", codes=codes)
        return False
    return True
