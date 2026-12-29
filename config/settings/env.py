"""Variables de entorno, validadas al arrancar.

Un valor faltante o inválido detiene el arranque con un mensaje claro, en vez de fallar
más tarde durante una petición.
"""

import re
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    django_secret_key: SecretStr = Field(min_length=1)
    django_debug: bool = False
    django_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    django_csrf_trusted_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    database_url: str
    # Conexiones que comparten las peticiones del servicio web; 0 = una por hilo, para Celery
    # y los comandos. `config/asgi.py` lo activa.
    database_pool_size: int = Field(default=0, ge=0, le=50)
    # Llaves Fernet separadas por comas: la primera cifra, todas descifran (rotación).
    encryption_keys: SecretStr = Field(min_length=1)
    redis_url: str | None = None
    # «celery»: workers aparte (local o plan de pago). «embedded»: hilo dentro del servicio
    # web, para Render gratis (PLAN.md §3, ADR 0007).
    dispatcher: Literal["celery", "embedded"] = "celery"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True
    # Correo propio del sistema (invitaciones, contraseña, verificación). Lo normal en línea es
    # Brevo: con su clave y el remitente basta, y mandan sobre las EMAIL_* de abajo.
    brevo_api_key: SecretStr = SecretStr("")
    brevo_from_email: str = ""
    brevo_from_name: str = "Cauce"
    # Otro servicio por API HTTP, donde los puertos de SMTP están bloqueados (Render gratis); o
    # SMTP, en desarrollo, a Mailpit.
    email_api_service: Literal["", "brevo", "resend", "postmark"] = ""
    email_api_key: SecretStr = SecretStr("")
    email_host: str = ""
    email_port: int = 1025
    email_host_user: str = ""
    email_host_password: SecretStr = SecretStr("")
    email_use_tls: bool = False
    default_from_email: str = "Cauce <no-responder@cauce.local>"
    site_url: str = "http://localhost:8010"
    # Buzón de Cloudflare: su dirección y el secreto que comparte con Django (ADR 0008).
    edge_url: str = ""
    edge_secret: SecretStr = SecretStr("")
    # Cabecera donde el proxy de enfrente pone la IP de quien visita. En Render, detrás de
    # Cloudflare: CF-Connecting-IP. Vacía = la conexión directa. Nunca X-Forwarded-For:
    # su primer valor lo escribe el visitante.
    client_ip_header: str = ""
    # Cloudflare Turnstile en el registro (gratis). Van las dos o ninguna.
    turnstile_site_key: str = ""
    turnstile_secret_key: SecretStr = SecretStr("")
    # Límites para no agotar un plan gratuito. 0 ejecuciones por día = sin tope.
    api_requests_per_minute: int = Field(default=300, ge=1)
    runs_per_day: int = Field(default=0, ge=0)
    # Página «Probar sin cuenta»: un espacio por visita, borrado a las 24 horas.
    demo_enabled: bool = False
    # Cada cuánto puede repetirse un horario, como mucho. En Render gratis conviene 60:
    # cada disparo despierta el servicio unos 15 minutos.
    schedule_min_minutes: int = Field(default=1, ge=1, le=1440)

    # Render los pone solo: así el servicio funciona sin escribir su dirección a mano.
    render_external_hostname: str = ""
    render_external_url: str = ""
    render_git_commit: str = ""

    @model_validator(mode="after")
    def defaults_from_render(self) -> "Env":
        if self.render_external_hostname and not self.django_allowed_hosts:
            self.django_allowed_hosts = [self.render_external_hostname]
        if self.render_external_url and "site_url" not in self.model_fields_set:
            self.site_url = self.render_external_url
        return self

    @model_validator(mode="after")
    def edge_needs_both(self) -> "Env":
        if bool(self.edge_url) != bool(self.edge_secret.get_secret_value()):
            raise ValueError("EDGE_URL y EDGE_SECRET van juntas.")
        if self.edge_url and len(self.edge_secret.get_secret_value()) < 32:
            raise ValueError("EDGE_SECRET necesita al menos 32 caracteres.")
        return self

    @field_validator("brevo_from_email", "brevo_from_name")
    @classmethod
    def without_quotes(cls, value: str) -> str:
        """Render guarda las comillas de «"Cauce"» como parte del valor; un `.env` las quita."""
        return value.strip().strip("\"'").strip()

    @model_validator(mode="after")
    def email_from_brevo(self) -> "Env":
        key = self.brevo_api_key.get_secret_value().strip()
        if not key:
            return self
        if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", self.brevo_from_email):
            raise ValueError("BREVO_API_KEY necesita un correo válido en BREVO_FROM_EMAIL.")
        if re.search(r"[<>\r\n]", self.brevo_from_name):
            raise ValueError("BREVO_FROM_NAME es solo el nombre, sin el correo.")
        self.email_api_service, self.email_api_key = "brevo", SecretStr(key)
        self.default_from_email = f"{self.brevo_from_name or 'Cauce'} <{self.brevo_from_email}>"
        return self

    @model_validator(mode="after")
    def email_api_needs_both(self) -> "Env":
        if bool(self.email_api_service) != bool(self.email_api_key.get_secret_value()):
            raise ValueError("EMAIL_API_SERVICE y EMAIL_API_KEY van juntas.")
        return self

    @model_validator(mode="after")
    def turnstile_needs_both(self) -> "Env":
        if bool(self.turnstile_site_key) != bool(self.turnstile_secret_key.get_secret_value()):
            raise ValueError("TURNSTILE_SITE_KEY y TURNSTILE_SECRET_KEY van juntas.")
        return self

    @field_validator("client_ip_header")
    @classmethod
    def not_forgeable(cls, value: str) -> str:
        if value.strip().lower() in {"x-forwarded-for", "forwarded"}:
            raise ValueError("CLIENT_IP_HEADER no puede ser una lista que escribe el visitante.")
        return value.strip()

    @field_validator("django_allowed_hosts", "django_csrf_trusted_origins", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_env() -> Env:
    return Env()  # type: ignore[call-arg]
