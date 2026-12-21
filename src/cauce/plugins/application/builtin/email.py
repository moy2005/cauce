"""Correo por SMTP o por API HTTP (Resend, Brevo, Postmark). En Render gratis el SMTP
saliente está bloqueado: ahí solo sirve la API (ADR 0010)."""

import re
from typing import Any, ClassVar

from pydantic import Field, field_validator

from cauce.plugins.application.responses import check
from cauce.plugins.domain.contract import (
    ActionPlugin,
    ConfigError,
    Email,
    PluginConfig,
    StepContext,
    register_plugin,
)

ADDRESS = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
MAX_RECIPIENTS = 20


def _plain(address: str) -> str:
    """Admite «Nombre <correo>» y devuelve solo el correo."""
    match = re.fullmatch(r"\s*(?:[^<>]*<)?([^<>\s]+)>?\s*", address)
    return match.group(1) if match else address.strip()


class EmailConfig(PluginConfig):
    sender: str = Field(
        min_length=3,
        max_length=200,
        title="De",
        description="Por ejemplo Ventas <ventas@tu-dominio.com>.",
    )
    to: str = Field(
        min_length=3,
        max_length=2000,
        title="Para",
        description="Uno o varios correos separados por comas (máximo 20).",
    )
    subject: str = Field(min_length=1, max_length=300, title="Asunto")
    text: str = Field(
        min_length=1,
        max_length=100_000,
        title="Mensaje",
        json_schema_extra={"widget": "textarea"},
    )
    html: str = Field(
        "", max_length=200_000, title="Mensaje en HTML", json_schema_extra={"widget": "textarea"}
    )

    @field_validator("sender")
    @classmethod
    def _sender(cls, value: str) -> str:
        if "{{" not in value and not ADDRESS.match(_plain(value)):
            raise ValueError("No parece un correo.")
        return value

    @field_validator("to")
    @classmethod
    def _to(cls, value: str) -> str:
        if "{{" in value:
            return value
        addresses = [a.strip() for a in value.split(",") if a.strip()]
        if not addresses or len(addresses) > MAX_RECIPIENTS:
            raise ValueError(f"Escribe de 1 a {MAX_RECIPIENTS} correos.")
        bad = [a for a in addresses if not ADDRESS.match(_plain(a))]
        if bad:
            raise ValueError("No parece un correo: " + ", ".join(bad[:3]) + ".")
        return value

    def message(self) -> Email:
        to = tuple(a.strip() for a in self.to.split(",") if a.strip())
        if not to or len(to) > MAX_RECIPIENTS or not all(ADDRESS.match(_plain(a)) for a in to):
            raise ConfigError("La lista de destinatarios no es válida.")
        return Email(self.sender, to, self.subject, self.text, self.html)


def _resend(ctx: StepContext, key: str, mail: Email) -> dict[str, Any]:
    body: dict[str, Any] = {
        "from": mail.sender,
        "to": list(mail.to),
        "subject": mail.subject,
        "text": mail.text,
    }
    if mail.html:
        body["html"] = mail.html
    response = ctx.http.request(
        "POST",
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {key}", "Idempotency-Key": ctx.idempotency_key},
        json=body,
    )
    data = check(response, "Resend").body()
    return {"id": data.get("id") if isinstance(data, dict) else None}


def _brevo(ctx: StepContext, key: str, mail: Email) -> dict[str, Any]:
    body: dict[str, Any] = {
        "sender": {"email": _plain(mail.sender)},
        "to": [{"email": _plain(a)} for a in mail.to],
        "subject": mail.subject,
        "textContent": mail.text,
    }
    if mail.html:
        body["htmlContent"] = mail.html
    response = ctx.http.request(
        "POST", "https://api.brevo.com/v3/smtp/email", headers={"api-key": key}, json=body
    )
    data = check(response, "Brevo").body()
    return {"id": data.get("messageId") if isinstance(data, dict) else None}


def _postmark(ctx: StepContext, key: str, mail: Email) -> dict[str, Any]:
    body: dict[str, Any] = {
        "From": mail.sender,
        "To": ", ".join(mail.to),
        "Subject": mail.subject,
        "TextBody": mail.text,
    }
    if mail.html:
        body["HtmlBody"] = mail.html
    response = ctx.http.request(
        "POST",
        "https://api.postmarkapp.com/email",
        headers={"X-Postmark-Server-Token": key, "Accept": "application/json"},
        json=body,
    )
    data = check(response, "Postmark").body()
    return {"id": data.get("MessageID") if isinstance(data, dict) else None}


SERVICES = {"resend": _resend, "brevo": _brevo, "postmark": _postmark}


@register_plugin
class SendEmail(ActionPlugin[EmailConfig]):
    key = "send_email"
    label = "Enviar correo"
    description = "Por API de correo o por SMTP."
    Config = EmailConfig
    credential_providers = ("email_api", "smtp")
    example: ClassVar[dict[str, Any]] = {
        "sender": "Ventas <ventas@ejemplo.com>",
        "to": "ana@ejemplo.com",
        "subject": "Bienvenida",
        "text": "Hola, Ana.",
    }

    def execute(self, config: EmailConfig, ctx: StepContext) -> dict[str, Any]:
        provider, values = ctx.need_credential()
        mail = config.message()
        if provider == "smtp":
            ctx.smtp.send(values, mail)
            return {"sent": True, "recipients": len(mail.to)}
        if provider != "email_api":
            raise ConfigError("Esa credencial no sirve para enviar correo.")
        service = SERVICES.get(values.get("service", ""))
        if service is None:
            raise ConfigError("Servicio de correo desconocido.")
        return {"sent": True, "recipients": len(mail.to), **service(ctx, values["api_key"], mail)}
