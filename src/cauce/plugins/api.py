"""Única entrada pública del módulo `plugins` para los demás módulos.

Importarlo registra los plugins incluidos.
"""

from cauce.plugins.application import builtin  # noqa: F401 - registra los plugins
from cauce.plugins.domain.catalog import TRIGGER, PluginInfo, catalog
from cauce.plugins.domain.contract import (
    REGISTRY,
    ActionPlugin,
    ConfigError,
    HttpClient,
    HttpResponse,
    PermanentError,
    PluginConfig,
    PluginError,
    SmtpSender,
    StepContext,
    StopBranch,
    Tables,
    TransientError,
    WaitFor,
)
from cauce.plugins.domain.forms import (
    PREFIX,
    FormField,
    form_fields,
    initial_values,
    parse_form,
    posted_rows,
    rows_for,
)
from cauce.plugins.domain.rows import RowsError, from_rows, to_rows
from cauce.plugins.infrastructure.context import live_context
from cauce.shared.domain.mail import Email

# Orden en que se ofrecen al agregar un paso.
_ORDER = (
    "trigger",
    "http_request",
    "transform",
    "condition",
    "filter",
    "set_variables",
    "wait",
    "send_email",
    "slack_message",
    "discord_message",
    "telegram_message",
    "github_issue",
    "datastore_insert",
    "datastore_query",
)
PLUGINS: dict[str, PluginInfo] = dict(
    sorted(
        catalog().items(),
        key=lambda item: _ORDER.index(item[0]) if item[0] in _ORDER else len(_ORDER),
    )
)


def get_plugin(key: str) -> PluginInfo | None:
    return PLUGINS.get(key)


def config_form(plugin: PluginInfo) -> list[FormField]:
    """Campos del formulario de un paso, generados desde el esquema de su configuración."""
    return form_fields(plugin.Config)


__all__ = [
    "PLUGINS",
    "PREFIX",
    "REGISTRY",
    "TRIGGER",
    "ActionPlugin",
    "ConfigError",
    "Email",
    "FormField",
    "HttpClient",
    "HttpResponse",
    "PermanentError",
    "PluginConfig",
    "PluginError",
    "PluginInfo",
    "RowsError",
    "SmtpSender",
    "StepContext",
    "StopBranch",
    "Tables",
    "TransientError",
    "WaitFor",
    "config_form",
    "from_rows",
    "get_plugin",
    "initial_values",
    "live_context",
    "parse_form",
    "posted_rows",
    "rows_for",
    "to_rows",
]
