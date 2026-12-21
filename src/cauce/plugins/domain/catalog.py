"""Catálogo de plugins (PLAN.md §6). En la fase 5 solo describe; ejecutar llega en la fase 6.

`trigger` es el inicio de todo flujo: recibe la entrada (webhook, horario o a mano, fase 8).
"""

from dataclasses import dataclass

TRIGGER = "trigger"


@dataclass(frozen=True, slots=True)
class PluginInfo:
    key: str
    label: str
    description: str
    credential_providers: tuple[str, ...] = ()

    @property
    def needs_credential(self) -> bool:
        return bool(self.credential_providers)


_HTTP = ("http_bearer", "http_header", "http_basic")

PLUGINS: dict[str, PluginInfo] = {
    plugin.key: plugin
    for plugin in (
        PluginInfo(TRIGGER, "Disparador", "Inicio del flujo: recibe los datos de entrada."),
        PluginInfo("http_request", "Petición HTTP", "Llama a cualquier API.", _HTTP),
        PluginInfo("transform", "Transformar", "Arma un JSON nuevo con plantillas."),
        PluginInfo("condition", "Condición", "Elige una rama según una expresión."),
        PluginInfo("filter", "Filtro", "Detiene el flujo si no se cumple una condición."),
        PluginInfo("wait", "Esperar", "Pausa hasta 15 minutos."),
        PluginInfo("set_variables", "Variables", "Guarda valores para los pasos siguientes."),
        PluginInfo(
            "send_email", "Enviar correo", "Por SMTP o por API de correo.", ("smtp", "email_api")
        ),
        PluginInfo("slack_message", "Mensaje de Slack", "Publica en un canal.", ("slack",)),
        PluginInfo("discord_message", "Mensaje de Discord", "Publica en un canal.", ("discord",)),
        PluginInfo("telegram_message", "Mensaje de Telegram", "Envía con un bot.", ("telegram",)),
        PluginInfo(
            "github_issue", "Issue de GitHub", "Abre un issue en un repositorio.", ("github",)
        ),
        PluginInfo("datastore_insert", "Guardar fila", "Agrega una fila a una tabla del espacio."),
        PluginInfo("datastore_query", "Buscar filas", "Consulta una tabla del espacio."),
    )
}


def get_plugin(key: str) -> PluginInfo | None:
    return PLUGINS.get(key)
