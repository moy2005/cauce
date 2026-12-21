from uuid import UUID

from cauce.vault.api import credential_summaries


class VaultCredentialLookup:
    """Adaptador del puerto `CredentialLookup` sobre la bóveda (solo nombres y proveedores)."""

    def providers(self, workspace_id: UUID, ids: set[UUID]) -> dict[UUID, str]:
        return {i: provider for i, _, provider in credential_summaries(workspace_id, ids=ids)}

    def names(self, workspace_id: UUID, ids: set[UUID]) -> dict[UUID, str]:
        return {i: name for i, name, _ in credential_summaries(workspace_id, ids=ids)}
