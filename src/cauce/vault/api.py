"""Única entrada pública del módulo `vault` para los demás módulos."""

from uuid import UUID

from cauce.vault.domain.errors import CredentialInUseError
from cauce.vault.interface import deps


def credential_summaries(
    workspace_id: UUID, *, ids: set[UUID] | None = None, providers: set[str] | None = None
) -> list[tuple[UUID, str, str]]:
    """(id, nombre, proveedor) de las credenciales del espacio. Nunca su valor."""
    return deps.store.summaries(workspace_id, ids=ids, providers=providers)


__all__ = ["CredentialInUseError", "credential_summaries"]
