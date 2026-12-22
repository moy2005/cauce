"""Correo por API HTTP: qué pide cada servicio (Resend, Brevo, Postmark).

Lo usan el paso «Enviar correo» y los correos del propio sistema (ADR 0010). Aquí solo se arma
la petición; quién la envía y con qué reglas de red lo decide cada uno.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Email:
    sender: str
    to: tuple[str, ...]
    subject: str
    text: str
    html: str = ""


@dataclass(frozen=True, slots=True)
class MailRequest:
    service: str  # nombre para los mensajes de error
    url: str
    headers: dict[str, str]
    body: dict[str, Any]
    id_field: str = field(default="id")

    def message_id(self, answer: Any) -> Any:
        return answer.get(self.id_field) if isinstance(answer, dict) else None


def split_address(address: str) -> tuple[str, str]:
    """«Ventas <v@x.com>» → («Ventas», «v@x.com»). Sin nombre, el primero va vacío."""
    match = re.fullmatch(r"\s*(?:([^<>]*)<)?([^<>\s]+)>?\s*", address)
    if not match:
        return "", address.strip()
    return (match.group(1) or "").strip().strip('"'), match.group(2)


def _resend(key: str, mail: Email, idempotency_key: str) -> MailRequest:
    body: dict[str, Any] = {
        "from": mail.sender,
        "to": list(mail.to),
        "subject": mail.subject,
        "text": mail.text,
    }
    if mail.html:
        body["html"] = mail.html
    headers = {"Authorization": f"Bearer {key}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return MailRequest("Resend", "https://api.resend.com/emails", headers, body)


def _brevo(key: str, mail: Email, _idempotency_key: str) -> MailRequest:
    name, address = split_address(mail.sender)
    body: dict[str, Any] = {
        "sender": {"email": address, **({"name": name} if name else {})},
        "to": [{"email": split_address(a)[1]} for a in mail.to],
        "subject": mail.subject,
        "textContent": mail.text,
    }
    if mail.html:
        body["htmlContent"] = mail.html
    url = "https://api.brevo.com/v3/smtp/email"
    return MailRequest("Brevo", url, {"api-key": key}, body, "messageId")


def _postmark(key: str, mail: Email, _idempotency_key: str) -> MailRequest:
    body: dict[str, Any] = {
        "From": mail.sender,
        "To": ", ".join(mail.to),
        "Subject": mail.subject,
        "TextBody": mail.text,
    }
    if mail.html:
        body["HtmlBody"] = mail.html
    headers = {"X-Postmark-Server-Token": key, "Accept": "application/json"}
    url = "https://api.postmarkapp.com/email"
    return MailRequest("Postmark", url, headers, body, "MessageID")


SERVICES: dict[str, Callable[[str, Email, str], MailRequest]] = {
    "resend": _resend,
    "brevo": _brevo,
    "postmark": _postmark,
}


def mail_request(
    service: str, key: str, mail: Email, *, idempotency_key: str = ""
) -> MailRequest | None:
    """`None` si el servicio no existe."""
    build = SERVICES.get(service)
    return build(key, mail, idempotency_key) if build else None
