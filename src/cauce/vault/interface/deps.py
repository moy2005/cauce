"""Raíz de composición: qué implementación usa cada puerto."""

from cauce.vault.infrastructure.cipher import KeyringCipher
from cauce.vault.infrastructure.store import DjangoCredentialStore

store = DjangoCredentialStore()
cipher = KeyringCipher()
