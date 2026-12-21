"""Catálogo de pasos: el inicio del flujo más cada plugin registrado.

`trigger` no es un plugin: marca el inicio y recibe la entrada (webhook, horario o a mano,
fase 8). Por eso no lleva configuración ni credencial.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cauce.plugins.domain.contract import REGISTRY, ActionPlugin

TRIGGER = "trigger"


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

    def config_errors(self, config: Mapping[str, Any]) -> dict[str, str]:
        if self.plugin is None:
            return {"__all__": "El inicio no lleva configuración."} if config else {}
        return self.plugin.config_errors(config)

    def config_messages(self, config: Mapping[str, Any]) -> list[str]:
        """Errores con el nombre visible del campo, para la lista de «falta resolver»."""
        titles = (
            {name: info.title or name for name, info in self.plugin.Config.model_fields.items()}
            if self.plugin
            else {}
        )
        return [
            f"{titles.get(name, name)}: {message}" if name != "__all__" else message
            for name, message in self.config_errors(config).items()
        ]


TRIGGER_INFO = PluginInfo(TRIGGER, "Disparador", "Inicio del flujo: recibe los datos de entrada.")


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
