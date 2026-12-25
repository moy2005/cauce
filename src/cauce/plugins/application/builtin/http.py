from typing import Any, ClassVar, Literal

from pydantic import Field, JsonValue

from cauce.plugins.application.responses import check
from cauce.plugins.domain.contract import (
    ActionPlugin,
    ConfigError,
    PluginConfig,
    StepContext,
    register_plugin,
)


class HttpRequestConfig(PluginConfig):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = Field("GET", title="Acción")
    url: str = Field(
        min_length=1,
        max_length=2000,
        title="Dirección web",
        description="Solo http o https, hacia internet: las direcciones internas se bloquean.",
    )
    headers: dict[str, str] = Field(default_factory=dict, title="Encabezados")
    query: dict[str, str] = Field(default_factory=dict, title="Parámetros")
    body: JsonValue = Field(
        None, title="Datos que se envían (JSON)", description="Vacío para no enviar."
    )
    fail_on_error: bool = Field(True, title="Detenerse si el servicio responde con un error")


def apply_credential(
    ctx: StepContext, headers: dict[str, str]
) -> tuple[dict[str, str], tuple[str, str] | None]:
    if ctx.credential is None:
        return headers, None
    provider, values = ctx.need_credential()
    if provider == "http_bearer":
        return {**headers, "Authorization": f"Bearer {values['token']}"}, None
    if provider == "http_header":
        return {**headers, values["header_name"]: values["header_value"]}, None
    if provider == "http_basic":
        return headers, (values["username"], values["password"])
    raise ConfigError("Esa credencial no sirve para una petición HTTP.")


@register_plugin
class HttpRequest(ActionPlugin[HttpRequestConfig]):
    key = "http_request"
    label = "Servicio web"
    description = "Pide o envía datos a otro programa por su dirección web."
    Config = HttpRequestConfig
    credential_providers = ("http_bearer", "http_header", "http_basic")
    optional_credential = True
    example: ClassVar[dict[str, Any]] = {
        "method": "POST",
        "url": "https://api.ejemplo.com/clientes",
        "body": {"a": 1},
    }

    def execute(self, config: HttpRequestConfig, ctx: StepContext) -> dict[str, Any]:
        headers, auth = apply_credential(ctx, dict(config.headers))
        headers.setdefault("Idempotency-Key", ctx.idempotency_key)
        response = ctx.http.request(
            config.method,
            config.url,
            headers=headers,
            params=config.query or None,
            json=config.body,
            auth=auth,
        )
        if config.fail_on_error:
            check(response, "El servidor")
        return {
            "status": response.status,
            "headers": dict(response.headers),
            "body": response.body(),
        }
