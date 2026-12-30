"""Correos del propio sistema: invitaciones, verificación y contraseña (ADR 0010).

Se envían en un hilo aparte: la página responde igual de rápido exista o no la cuenta, y un
servicio de correo caído no se convierte en un error para quien visita.
"""

import re
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import structlog
from django.conf import settings
from django.core.mail import EmailMessage, send_mail
from django.core.mail.backends.base import BaseEmailBackend
from django.db import transaction
from django.template.loader import render_to_string

from cauce.shared.domain.mail import Email, mail_request

log = structlog.get_logger("cauce.mail")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cauce-correo")


# Por qué falló el último correo; vacío si salió. `/health/ready` lo muestra, porque quien pidió
# el correo no se entera y los registros del servidor no siempre están a la mano.
last_failure = ""


class MailServiceError(Exception):
    """El servicio de correo rechazó el mensaje. Nunca incluye destinatario ni llave."""


class ApiEmailBackend(BaseEmailBackend):
    """Backend de correo de Django por API HTTP: Render gratis bloquea los puertos de SMTP."""

    transport: httpx.BaseTransport | None = None  # las pruebas ponen el suyo

    def send_messages(self, email_messages: Sequence[EmailMessage]) -> int:
        sent = 0
        with httpx.Client(timeout=10, transport=self.transport) as client:
            for message in email_messages:
                try:
                    self._send(client, message)
                    sent += 1
                except (httpx.HTTPError, MailServiceError):
                    if not self.fail_silently:
                        raise
        return sent

    def _send(self, client: httpx.Client, message: EmailMessage) -> None:
        html = next((str(a[0]) for a in getattr(message, "alternatives", [])), "")
        mail = Email(
            message.from_email, tuple(message.to), str(message.subject), str(message.body), html
        )
        request = mail_request(settings.EMAIL_API_SERVICE, settings.EMAIL_API_KEY, mail)
        if request is None:
            raise MailServiceError("Servicio de correo desconocido.")
        answer = client.post(request.url, headers=request.headers, json=request.body)
        if answer.is_error:
            raise MailServiceError(
                f"{request.service} respondió {answer.status_code}{_reason(answer)}."
            )


def _reason(answer: httpx.Response) -> str:
    """Solo el código del error («unauthorized»): el mensaje puede traer correos o IP."""
    try:
        body = answer.json()
    except ValueError:
        return ""
    code = body.get("code") or body.get("name") if isinstance(body, dict) else ""
    return f" ({code})" if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code) else ""


def _deliver(
    to: str, subject: str, template: str, context: Mapping[str, Any], html: str = ""
) -> None:
    global last_failure
    try:
        text = render_to_string(template, dict(context))
        rich = render_to_string(html, dict(context)) if html else None
        send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, [to], html_message=rich)
        last_failure = ""
        log.info("mail_sent", template=template)
    except Exception as error:
        # Sin el destinatario: es un dato personal.
        detail = str(error) if isinstance(error, MailServiceError) else type(error).__name__
        last_failure = detail
        log.error("mail_failed", template=template, error=detail)


def post(
    to: str, subject: str, template: str, context: Mapping[str, Any], *, html: str = ""
) -> None:
    """Envía al confirmarse la transacción. Nunca falla hacia quien llama."""
    if settings.MAIL_INLINE:
        transaction.on_commit(lambda: _deliver(to, subject, template, context, html))
    else:
        transaction.on_commit(
            lambda: _pool.submit(_deliver, to, subject, template, context, html) and None
        )
