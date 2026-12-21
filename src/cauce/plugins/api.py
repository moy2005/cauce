"""Única entrada pública del módulo `plugins` para los demás módulos."""

from cauce.plugins.domain.catalog import PLUGINS, TRIGGER, PluginInfo, get_plugin

__all__ = ["PLUGINS", "TRIGGER", "PluginInfo", "get_plugin"]
