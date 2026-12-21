"""Única entrada pública del módulo `vault` para los demás módulos."""

from uuid import UUID

from cauce.vault.application import credentials
from cauce.vault.domain.errors import CredentialInUseError
from cauce.vault.interface import deps


def credential_summaries(
    workspace_id: UUID, *, ids: set[UUID] | None = None, providers: set[str] | None = None
) -> list[tuple[UUID, str, str]]:
    """(id, nombre, proveedor) de las credenciales del espacio. Nunca su valor."""
    return deps.store.summaries(workspace_id, ids=ids, providers=providers)


def open_credential(workspace_id: UUID, credential_id: UUID) -> tuple[str, dict[str, str]]:
    """(proveedor, valores) descifrados para un paso del motor, siempre dentro del espacio.

    Se llama dentro de `secret_scope()`; los valores quedan anotados para redactarlos.
    """
    return credentials.open_credential(
        workspace_id, credential_id, store=deps.store, cipher=deps.cipher
    )


__all__ = ["CredentialInUseError", "credential_summaries", "open_credential"]
