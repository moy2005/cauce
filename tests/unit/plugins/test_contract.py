"""Prueba de contrato para todos los plugins registrados (PLAN.md §6)."""

import json
from typing import Any, ClassVar

import pytest

from cauce.plugins.api import (
    PLUGINS,
    REGISTRY,
    TRIGGER,
    ActionPlugin,
    ConfigError,
    PluginConfig,
    PluginInfo,
    StopBranch,
    WaitFor,
    config_form,
)
from cauce.plugins.domain.contract import DuplicatePluginError, register_plugin
from cauce.vault.domain.providers import PROVIDERS
from tests.unit.plugins.fakes import FakeHttp, make_ctx

ACTIONS = [info for info in PLUGINS.values() if info.key != TRIGGER]

# Una credencial de ejemplo por proveedor, para ejecutar cada plugin de punta a punta.
CREDENTIALS: dict[str, dict[str, str]] = {
    "http_bearer": {"token": "t"},
    "http_header": {"header_name": "X-Key", "header_value": "v"},
    "http_basic": {"username": "u", "password": "p"},
    "smtp": {"host": "smtp.ejemplo.com", "port": "587", "username": "u", "password": "p"},
    "email_api": {"service": "resend", "api_key": "k"},
    "slack": {"webhook_url": "https://hooks.slack.com/services/T0/B0/x"},
    "discord": {"webhook_url": "https://discord.com/api/webhooks/1/x"},
    "telegram": {"bot_token": "1:x"},
    "github": {"token": "ghp_x"},
}


def _ids(info: PluginInfo) -> str:
    return info.key


def test_catalog_is_complete_and_ordered() -> None:
    assert next(iter(PLUGINS)) == TRIGGER
    assert set(PLUGINS) - {TRIGGER} == set(REGISTRY)
    assert len(ACTIONS) >= 13


@pytest.mark.parametrize("info", ACTIONS, ids=_ids)
class TestEveryPlugin:
    def test_metadata(self, info: PluginInfo) -> None:
        plugin = info.plugin
        assert plugin is not None
        assert plugin.label
        assert plugin.description
        assert plugin.version >= 1
        assert issubclass(plugin.Config, PluginConfig)
        assert plugin.Config.model_config.get("extra") == "forbid"

    def test_credential_providers_exist(self, info: PluginInfo) -> None:
        assert all(p in PROVIDERS for p in info.credential_providers)
        assert all(p in CREDENTIALS for p in info.credential_providers)

    def test_example_is_valid_and_unknown_fields_are_refused(self, info: PluginInfo) -> None:
        assert info.config_errors(info.plugin.example) == {}  # type: ignore[union-attr]
        errors = info.config_errors({**info.plugin.example, "sobra": 1})  # type: ignore[union-attr]
        assert "sobra" in errors

    def test_form_can_be_drawn(self, info: PluginInfo) -> None:
        fields = config_form(info)
        assert fields
        assert {f.name for f in fields} == set(info.plugin.Config.model_fields)  # type: ignore[union-attr]
        assert all(f.label for f in fields)

    def test_runs_with_its_example(self, info: PluginInfo) -> None:
        plugin = info.plugin
        assert plugin is not None
        provider = info.credential_providers[0] if info.needs_credential else None
        ctx = make_ctx(
            http=FakeHttp(
                body=b'{"id": "1", "number": 7, "html_url": "u", "result": {"message_id": 3}}'
            ),
            credential=CREDENTIALS[provider] if provider else None,
            provider=provider,
        )
        try:
            output = plugin().run(plugin.example, ctx)
        except StopBranch:
            return
        except WaitFor as wait:
            output = wait.output
        assert isinstance(output, dict)
        json.dumps(output)  # la salida se guarda como JSON


def test_bad_config_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="Mínimo 1"):
        PLUGINS["wait"].plugin.parse({"seconds": 0})  # type: ignore[union-attr]


def test_registry_refuses_bad_or_duplicate_keys() -> None:
    class Config(PluginConfig):
        pass

    def make(key: str) -> type[ActionPlugin[Any]]:
        class Plugin(ActionPlugin[Config]):
            label = "x"
            description = "x"
            example: ClassVar[dict[str, Any]] = {}

            def execute(self, config: Config, ctx: Any) -> dict[str, Any]:
                return {}

        Plugin.key = key
        Plugin.Config = Config
        return Plugin

    with pytest.raises(DuplicatePluginError):
        register_plugin(make("transform"))
    with pytest.raises(ValueError, match="Clave de plugin"):
        register_plugin(make("Mal Nombre"))
    assert "Mal Nombre" not in REGISTRY
