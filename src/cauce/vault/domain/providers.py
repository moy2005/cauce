"""Proveedores de credenciales y la validación de sus campos (PLAN.md §2, función 2).

Todos los campos de una credencial se cifran juntos, aunque no todos sean secretos (el host
de SMTP, por ejemplo): así una credencial se reemplaza completa y nunca se lee de vuelta.
Los campos `secret` además se anotan para la redacción al usarlos.
"""

import base64
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import quote, urlsplit

from cauce.vault.domain.errors import InvalidCredentialError

FieldKind = Literal["text", "secret", "port", "choice"]

MIN_SECRET_LENGTH = 8
MAX_SECRET_LENGTH = 4096
MAX_TEXT_LENGTH = 255
# Solo se muestran los últimos 4 caracteres de un secreto largo; de uno corto, nada.
HINT_MIN_LENGTH = 16
HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}$")
HOSTNAME = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
TELEGRAM_TOKEN = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,}$")


@dataclass(frozen=True, slots=True)
class FieldSpec:
    name: str
    label: str
    kind: FieldKind = "text"
    hint: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    default: str = ""
    url_prefixes: tuple[str, ...] = ()
    pattern: re.Pattern[str] | None = None
    pattern_message: str = ""

    @property
    def is_secret(self) -> bool:
        return self.kind == "secret"


@dataclass(frozen=True, slots=True)
class Provider:
    key: str
    label: str
    description: str
    fields: tuple[FieldSpec, ...]
    hint_field: str
    basic_auth: bool = field(default=False)


_SECRET_HINT = "Se guarda cifrado. Después solo verás sus últimos 4 caracteres."  # noqa: S105 - texto de ayuda

PROVIDERS: dict[str, Provider] = {
    provider.key: provider
    for provider in (
        Provider(
            "http_bearer",
            "Otro servicio, con token",
            "El servicio te da un token y lo pide como «Bearer».",
            (FieldSpec("token", "Token", "secret", _SECRET_HINT),),
            hint_field="token",
        ),
        Provider(
            "http_header",
            "Otro servicio, con clave en un encabezado",
            "El servicio te da una clave y te dice en qué encabezado va, como «X-Api-Key».",
            (
                FieldSpec(
                    "header_name",
                    "Nombre del encabezado",
                    hint="Por ejemplo X-Api-Key.",
                    pattern=HEADER_NAME,
                    pattern_message="Usa solo letras, números y guiones, sin espacios.",
                ),
                FieldSpec("header_value", "Valor", "secret", _SECRET_HINT),
            ),
            hint_field="header_value",
        ),
        Provider(
            "http_basic",
            "Otro servicio, con usuario y contraseña",
            "El servicio pide el usuario y la contraseña en cada llamada.",
            (
                FieldSpec("username", "Usuario"),
                FieldSpec("password", "Contraseña", "secret", _SECRET_HINT),
            ),
            hint_field="password",
            basic_auth=True,
        ),
        Provider(
            "smtp",
            "Correo de tu propio servidor",
            "Con los datos SMTP que te da tu proveedor. Algunos alojamientos lo bloquean.",
            (
                FieldSpec(
                    "host",
                    "Servidor",
                    hint="Por ejemplo smtp.tu-dominio.com.",
                    pattern=HOSTNAME,
                    pattern_message="Escribe solo el nombre del servidor, sin «smtp://».",
                ),
                FieldSpec("port", "Puerto", "port", default="587"),
                FieldSpec(
                    "security",
                    "Seguridad",
                    "choice",
                    choices=(("starttls", "STARTTLS (puerto 587)"), ("tls", "TLS (puerto 465)")),
                    default="starttls",
                ),
                FieldSpec("username", "Usuario"),
                FieldSpec("password", "Contraseña", "secret", _SECRET_HINT),
            ),
            hint_field="password",
        ),
        Provider(
            "email_api",
            "Correo con Resend, Brevo o Postmark",
            "Envía correos con la llave de tu cuenta en uno de esos servicios.",
            (
                FieldSpec(
                    "service",
                    "Servicio",
                    "choice",
                    choices=(("resend", "Resend"), ("brevo", "Brevo"), ("postmark", "Postmark")),
                    default="resend",
                ),
                FieldSpec("api_key", "Llave de API", "secret", _SECRET_HINT),
            ),
            hint_field="api_key",
        ),
        Provider(
            "slack",
            "Slack",
            "Escribe en un canal. Crea ahí un «webhook entrante» y copia su dirección.",
            (
                FieldSpec(
                    "webhook_url",
                    "URL del webhook",
                    "secret",
                    "Empieza con https://hooks.slack.com/. " + _SECRET_HINT,
                    url_prefixes=("https://hooks.slack.com/",),
                ),
            ),
            hint_field="webhook_url",
        ),
        Provider(
            "discord",
            "Discord",
            "Escribe en un canal. En sus ajustes, crea un webhook y copia su dirección.",
            (
                FieldSpec(
                    "webhook_url",
                    "URL del webhook",
                    "secret",
                    "Empieza con https://discord.com/api/webhooks/. " + _SECRET_HINT,
                    url_prefixes=(
                        "https://discord.com/api/webhooks/",
                        "https://discordapp.com/api/webhooks/",
                    ),
                ),
            ),
            hint_field="webhook_url",
        ),
        Provider(
            "telegram",
            "Telegram",
            "Escribe en un chat. Crea un bot con @BotFather y copia su token.",
            (
                FieldSpec(
                    "bot_token",
                    "Token del bot",
                    "secret",
                    "Tiene la forma 123456789:ABC…. " + _SECRET_HINT,
                    pattern=TELEGRAM_TOKEN,
                    pattern_message="No parece un token de bot de Telegram (número:clave).",
                ),
            ),
            hint_field="bot_token",
        ),
        Provider(
            "github",
            "GitHub",
            "Crea avisos (issues) en tus repositorios, con un token de acceso personal.",
            (FieldSpec("token", "Token", "secret", _SECRET_HINT),),
            hint_field="token",
        ),
    )
}


def get_provider(key: str) -> Provider | None:
    return PROVIDERS.get(key)


def _check(spec: FieldSpec, value: str) -> str | None:
    """Devuelve el mensaje de error del campo, o `None` si está bien."""
    if not value:
        return "Este campo es obligatorio."
    if any(ch in value for ch in "\r\n\x00"):
        return "No puede tener saltos de línea."
    if spec.kind == "secret":
        if len(value) < MIN_SECRET_LENGTH:
            return f"Debe tener al menos {MIN_SECRET_LENGTH} caracteres."
        if len(value) > MAX_SECRET_LENGTH:
            return f"Puede tener hasta {MAX_SECRET_LENGTH} caracteres."
    elif len(value) > MAX_TEXT_LENGTH:
        return f"Puede tener hasta {MAX_TEXT_LENGTH} caracteres."
    if spec.kind == "port" and not (value.isdigit() and 1 <= int(value) <= 65535):
        return "Escribe un puerto entre 1 y 65535."
    if spec.kind == "choice" and value not in dict(spec.choices):
        return "Elige una opción de la lista."
    if spec.url_prefixes and (
        not value.startswith(spec.url_prefixes) or not urlsplit(value).path.strip("/")
    ):
        return f"Debe empezar con {spec.url_prefixes[0]}"
    if spec.pattern and not spec.pattern.fullmatch(value):
        return spec.pattern_message
    return None


def validate(provider: Provider, values: Mapping[str, str]) -> dict[str, str]:
    """Limpia y valida. Lanza `InvalidCredentialError` con un mensaje por campo."""
    clean: dict[str, str] = {}
    errors: dict[str, str] = {}
    for spec in provider.fields:
        raw = values.get(spec.name) or spec.default
        value = raw if spec.is_secret else raw.strip()
        if spec.is_secret and value != value.strip():
            errors[spec.name] = "Sobran espacios al inicio o al final."
            continue
        message = _check(spec, value)
        if message:
            errors[spec.name] = message
        else:
            clean[spec.name] = value
    if errors:
        raise InvalidCredentialError(errors)
    return clean


def hint(provider: Provider, values: Mapping[str, str]) -> str:
    value = values.get(provider.hint_field, "")
    return value[-4:] if len(value) >= HINT_MIN_LENGTH else ""


def secrets_of(provider: Provider, values: Mapping[str, str]) -> list[str]:
    """Todo lo que debe redactarse al usar la credencial, también en sus formas derivadas."""
    found: set[str] = set()
    for spec in provider.fields:
        if spec.is_secret and values.get(spec.name):
            value = values[spec.name]
            found |= {value, quote(value, safe="")}
    if provider.basic_auth:
        pair = f"{values.get('username', '')}:{values.get('password', '')}"
        found.add(base64.b64encode(pair.encode()).decode())
    return sorted(found)
