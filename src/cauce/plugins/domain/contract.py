"""Contrato de los plugins (PLAN.md §6).

Un plugin recibe su configuración ya evaluada (las plantillas resueltas) y validada con su
modelo Pydantic, más un `StepContext` con lo justo: credencial descifrada, clave de
idempotencia, cliente HTTP seguro, tablas del espacio, envío SMTP, reloj y log con
redacción. Nunca toca el ORM ni la red por su cuenta.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
Json = Any


# Errores tipados: el motor (fase 7) decide reintentar o no según la clase.


class PluginError(Exception):
    code: ClassVar[str] = "plugin_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code  # type: ignore[misc]


class TransientError(PluginError):
    """Puede salir bien si se reintenta: 429, 5xx, tiempo agotado, red caída."""

    code = "transient"

    def __init__(self, message: str, *, code: str | None = None, retry_after: float | None = None):
        super().__init__(message, code=code)
        self.retry_after = retry_after


class PermanentError(PluginError):
    """Reintentar no sirve: 4xx, destino bloqueado, respuesta demasiado grande."""

    code = "permanent"


class ConfigError(PluginError):
    """La configuración no sirve para este plugin (por ejemplo, tras evaluar plantillas)."""

    code = "config"


class StopBranch(Exception):  # noqa: N818 - es una señal, no un error
    """Un filtro no se cumplió: los pasos que dependen de este se saltan."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class WaitFor(Exception):  # noqa: N818 - es una señal, no un error
    """El paso ya hizo lo suyo y debe esperar: el motor lo agenda y libera el hilo.

    Al cumplirse el tiempo termina bien con `output`, sin volver a llamar al plugin.
    """

    def __init__(self, seconds: float, output: Json = None) -> None:
        super().__init__(f"Espera de {seconds} s")
        self.seconds = seconds
        self.output = output


# Puertos que el contexto ofrece


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def body(self) -> Json:
        """JSON si la respuesta lo es; si no, texto."""
        kind = self.headers.get("content-type", "")
        if "json" in kind:
            import json

            try:
                return json.loads(self.content)
            except ValueError:
                return self.text
        return self.text


class HttpClient(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json: Json = None,
        auth: tuple[str, str] | None = None,
    ) -> HttpResponse: ...


class Tables(Protocol):
    def insert(self, table: str, values: Mapping[str, Json]) -> dict[str, Json]: ...
    def query(self, table: str, where: Mapping[str, Json], limit: int) -> list[dict[str, Json]]: ...


@dataclass(frozen=True, slots=True)
class Email:
    sender: str
    to: tuple[str, ...]
    subject: str
    text: str
    html: str = ""


class SmtpSender(Protocol):
    def send(self, credential: Mapping[str, str], message: Email) -> None: ...


@dataclass(frozen=True, slots=True)
class StepContext:
    workspace_id: Any
    node_key: str
    idempotency_key: str
    http: HttpClient
    tables: Tables
    smtp: SmtpSender
    credential: Mapping[str, str] | None = None
    credential_provider: str | None = None
    now: Callable[[], datetime] = field(default=datetime.now)
    log: Callable[..., None] = field(default=lambda *_args, **_kwargs: None)

    def need_credential(self) -> tuple[str, Mapping[str, str]]:
        if self.credential is None or self.credential_provider is None:
            raise ConfigError("Este paso necesita una credencial.", code="missing_credential")
        return self.credential_provider, self.credential


# Plugins


class PluginConfig(BaseModel):
    """Base de toda configuración: campos desconocidos son un error."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class ActionPlugin[ConfigT: PluginConfig](ABC):
    key: ClassVar[str]
    version: ClassVar[int] = 1
    label: ClassVar[str]
    description: ClassVar[str]
    Config: ClassVar[type[PluginConfig]]
    # Proveedores de credencial que acepta (vacío: no usa). Algunos aceptan varios.
    credential_providers: ClassVar[tuple[str, ...]] = ()
    # Si acepta credencial pero puede ir sin ella (por ejemplo, una API pública).
    optional_credential: ClassVar[bool] = False
    # Configuración de ejemplo, válida: la usa la prueba de contrato y el formulario.
    example: ClassVar[dict[str, Json]] = {}

    @abstractmethod
    def execute(self, config: ConfigT, ctx: StepContext) -> dict[str, Json]: ...

    @classmethod
    def parse(cls, config: Mapping[str, Json]) -> ConfigT:
        try:
            return cls.Config.model_validate(dict(config))  # type: ignore[return-value]
        except ValidationError as invalid:
            raise ConfigError(_describe(invalid)) from invalid

    @classmethod
    def config_errors(cls, config: Mapping[str, Json]) -> dict[str, str]:
        """Errores por campo, en español, para el formulario y la publicación."""
        try:
            cls.Config.model_validate(dict(config))
        except ValidationError as invalid:
            return field_errors(invalid)
        return {}

    def run(self, config: Mapping[str, Json], ctx: StepContext) -> dict[str, Json]:
        return self.execute(self.parse(config), ctx)


_MESSAGES = {
    "missing": "Este campo es obligatorio.",
    "extra_forbidden": "Este campo no existe para este tipo de paso.",
    "string_type": "Debe ser texto.",
    "int_type": "Debe ser un número entero.",
    "int_parsing": "Debe ser un número entero.",
    "bool_type": "Debe ser sí o no.",
    "bool_parsing": "Debe ser sí o no.",
    "dict_type": "Debe ser un objeto JSON: {…}.",
    "list_type": "Debe ser una lista JSON: […].",
    "literal_error": "Elige una de las opciones.",
    "greater_than_equal": "Es demasiado chico.",
    "less_than_equal": "Es demasiado grande.",
    "string_too_short": "No puede quedar vacío.",
    "string_too_long": "Es demasiado largo.",
    "too_long": "Tiene demasiados elementos.",
    "string_pattern_mismatch": "No tiene el formato esperado.",
}


def field_errors(invalid: ValidationError) -> dict[str, str]:
    errors: dict[str, str] = {}
    for item in invalid.errors():
        name = str(item["loc"][0]) if item["loc"] else "__all__"
        message = item.get("ctx", {}).get("message") if item["type"] == "value_error" else None
        text = message or _MESSAGES.get(item["type"], item["msg"])
        if "ge" in item.get("ctx", {}):
            text = f"Mínimo {item['ctx']['ge']}."
        if "le" in item.get("ctx", {}):
            text = f"Máximo {item['ctx']['le']}."
        errors.setdefault(name, str(text))
    return errors


def _describe(invalid: ValidationError) -> str:
    return " ".join(f"{name}: {message}" for name, message in field_errors(invalid).items())


# Registro


class DuplicatePluginError(Exception):
    pass


REGISTRY: dict[str, type[ActionPlugin[Any]]] = {}


def register_plugin[P: type[ActionPlugin[Any]]](cls: P) -> P:
    """Decorador. Dos plugins con la misma clave es un error al arrancar, no en silencio."""
    if not KEY.fullmatch(cls.key):
        raise ValueError(f"Clave de plugin inválida: {cls.key!r}")
    if cls.key in REGISTRY:
        raise DuplicatePluginError(f"El plugin «{cls.key}» ya está registrado.")
    REGISTRY[cls.key] = cls
    return cls
