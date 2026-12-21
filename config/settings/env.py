"""Variables de entorno, validadas al arrancar.

Un valor faltante o inválido detiene el arranque con un mensaje claro, en vez de fallar
más tarde durante una petición.
"""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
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
    # Llaves Fernet separadas por comas: la primera cifra, todas descifran (rotación).
    encryption_keys: SecretStr = Field(min_length=1)
    redis_url: str | None = None
    # «celery»: workers aparte (local o plan de pago). «embedded»: hilo dentro del servicio
    # web, para Render gratis (PLAN.md §3, ADR 0007).
    dispatcher: Literal["celery", "embedded"] = "celery"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True
    # Correo propio del sistema (invitaciones). En desarrollo llega a Mailpit.
    email_host: str = ""
    email_port: int = 1025
    email_host_user: str = ""
    email_host_password: SecretStr = SecretStr("")
    email_use_tls: bool = False
    default_from_email: str = "Cauce <no-responder@cauce.local>"
    site_url: str = "http://localhost:8010"

    @field_validator("django_allowed_hosts", "django_csrf_trusted_origins", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_env() -> Env:
    return Env()  # type: ignore[call-arg]
