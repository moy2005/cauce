"""Catálogo de pasos: el inicio del flujo más cada plugin registrado.

`trigger` no es un plugin: marca el inicio y recibe la entrada (webhook, horario o a mano,
fase 8). No corre código ni lleva credencial; solo guarda datos de ejemplo para probar.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import Field, JsonValue, ValidationError

from cauce.plugins.domain.contract import REGISTRY, ActionPlugin, PluginConfig, field_errors

TRIGGER = "trigger"


class TriggerConfig(PluginConfig):
    sample: dict[str, JsonValue] = Field(
        default_factory=dict,
        title="Datos de ejemplo",
        description="Lo que aparece ya escrito cuando ejecutas el flujo a mano. Lo que manda otro "
        "programa llega con «body.» delante.",
        json_schema_extra={"nested": True},
    )


@dataclass(frozen=True, slots=True)
class PluginInfo:
    key: str
    label: str
    description: str
    credential_providers: tuple[str, ...] = ()
    plugin: type[ActionPlugin[Any]] | None = None
    optional_credential: bool = False

    @property
    def accepts_credential(self) -> bool:
        return bool(self.credential_providers)

    @property
    def needs_credential(self) -> bool:
        return self.accepts_credential and not self.optional_credential

    @property
    def version(self) -> int:
        return self.plugin.version if self.plugin else 1

    @property
    def Config(self) -> type[PluginConfig]:  # noqa: N802 - igual que en `ActionPlugin`
        return self.plugin.Config if self.plugin else TriggerConfig

    def config_errors(self, config: Mapping[str, Any]) -> dict[str, str]:
        if self.plugin is not None:
            return self.plugin.config_errors(config)
        try:
            TriggerConfig.model_validate(dict(config))
        except ValidationError as invalid:
            return field_errors(invalid)
        return {}

    def config_messages(self, config: Mapping[str, Any]) -> list[str]:
        """Errores con el nombre visible del campo, para la lista de «falta resolver»."""
        titles = {name: info.title or name for name, info in self.Config.model_fields.items()}
        return [
            f"{titles.get(name, name)}: {message}" if name != "__all__" else message
            for name, message in self.config_errors(config).items()
        ]


TRIGGER_INFO = PluginInfo(
    TRIGGER, "Punto de partida", "Recibe los datos con los que empieza el flujo."
)


def info_of(plugin: type[ActionPlugin[Any]]) -> PluginInfo:
    return PluginInfo(
        plugin.key,
        plugin.label,
        plugin.description,
        plugin.credential_providers,
        plugin,
        plugin.optional_credential,
    )


def catalog() -> dict[str, PluginInfo]:
    return {TRIGGER: TRIGGER_INFO, **{key: info_of(cls) for key, cls in REGISTRY.items()}}
