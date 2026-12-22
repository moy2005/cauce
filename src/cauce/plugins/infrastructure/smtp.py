"""Envío por SMTP con el mismo filtro de destinos que HTTP.

Se conecta a la IP ya validada y verifica el certificado contra el nombre del servidor.
En Render gratis el SMTP saliente está bloqueado (ADR 0010); sirve en local y en otros
servidores.
"""

import smtplib
import socket
import ssl
from collections.abc import Mapping
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

from cauce.plugins.domain.contract import PermanentError, TransientError
from cauce.plugins.infrastructure.network import Resolver, safe_address, system_resolver
from cauce.shared.domain.mail import Email

TIMEOUT_S = 30.0


class _PinnedSMTP(smtplib.SMTP):
    """SMTP que se conecta a `address` pero usa `hostname` para TLS y para saludar."""

    def __init__(self, hostname: str, address: str, port: int, timeout: float) -> None:
        self._pinned = address
        super().__init__(timeout=timeout)
        self.connect(hostname, port)
        self._host = hostname

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:  # noqa: ARG002
        return socket.create_connection((self._pinned, port), timeout)


class _PinnedSMTPS(_PinnedSMTP):
    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        raw = super()._get_socket(host, port, timeout)
        return ssl.create_default_context().wrap_socket(raw, server_hostname=host)


def build_message(mail: Email) -> EmailMessage:
    message = EmailMessage()
    message["From"] = mail.sender
    message["To"] = ", ".join(mail.to)
    message["Subject"] = mail.subject
    message["Message-ID"] = make_msgid(domain="cauce")
    message.set_content(mail.text)
    if mail.html:
        message.add_alternative(mail.html, subtype="html")
    return message


class SafeSmtpSender:
    def __init__(self, *, resolver: Resolver = system_resolver, factory: Any = None) -> None:
        self._resolver = resolver
        self._factory = factory

    def send(self, credential: Mapping[str, str], message: Email) -> None:
        host, port = credential["host"], int(credential.get("port") or 587)
        address = safe_address(host, port, self._resolver)
        secure = credential.get("security", "starttls")
        kind = _PinnedSMTPS if secure == "tls" else _PinnedSMTP
        try:
            with (self._factory or kind)(host, address, port, TIMEOUT_S) as client:
                if secure != "tls":
                    client.starttls(context=ssl.create_default_context())
                client.login(credential["username"], credential["password"])
                client.send_message(build_message(message))
        except smtplib.SMTPAuthenticationError as denied:
            raise PermanentError(
                "El servidor de correo rechazó el usuario o la contraseña.", code="smtp_auth"
            ) from denied
        except smtplib.SMTPRecipientsRefused as refused:
            raise PermanentError(
                "El servidor rechazó los destinatarios.", code="smtp_recipients"
            ) from refused
        except (smtplib.SMTPException, OSError) as broken:
            raise TransientError(
                f"No se pudo enviar por SMTP: {type(broken).__name__}.", code="smtp_error"
            ) from broken
