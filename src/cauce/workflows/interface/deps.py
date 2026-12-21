"""Raíz de composición: qué implementación usa cada puerto."""

from cauce.workflows.infrastructure.credentials import VaultCredentialLookup
from cauce.workflows.infrastructure.store import DjangoWorkflowStore

store = DjangoWorkflowStore()
credentials = VaultCredentialLookup()
