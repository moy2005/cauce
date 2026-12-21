"""Plugins incluidos. Importar este paquete los registra (descubrimiento al arrancar)."""

from cauce.plugins.application.builtin import core, datastore, email, http, messaging

__all__ = ["core", "datastore", "email", "http", "messaging"]
