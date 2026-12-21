from collections.abc import Iterator
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cauce.vault.domain.credentials import CredentialInfo, SealedCredential


class Cipher(Protocol):
    @property
    def primary_id(self) -> str: ...

    def seal(self, plaintext: bytes, context: str) -> tuple[bytes, str]: ...
    def open(self, ciphertext: bytes, context: str) -> bytes: ...


class CredentialStore(Protocol):
    def list(self, workspace_id: UUID) -> list[CredentialInfo]: ...
    def get(self, workspace_id: UUID, credential_id: UUID) -> CredentialInfo | None: ...
    def sealed(self, workspace_id: UUID, credential_id: UUID) -> SealedCredential | None: ...
    def name_taken(self, workspace_id: UUID, name: str, *, exclude: UUID | None = None) -> bool: ...
    def create(
        self,
        credential_id: UUID,
        workspace_id: UUID,
        name: str,
        provider: str,
        sealed: tuple[bytes, str],
        hint: str,
        created_by: UUID,
        now: datetime,
    ) -> CredentialInfo: ...
    def replace(
        self,
        workspace_id: UUID,
        credential_id: UUID,
        name: str,
        sealed: tuple[bytes, str],
        hint: str,
        now: datetime,
    ) -> CredentialInfo | None: ...
    def delete(self, workspace_id: UUID, credential_id: UUID) -> bool: ...
    def count_stale(self, primary_key_id: str, workspace_id: UUID | None = None) -> int: ...
    def stale(
        self, primary_key_id: str, workspace_id: UUID | None = None, *, batch: int = 200
    ) -> Iterator[SealedCredential]: ...
    def swap_ciphertext(
        self, credential_id: UUID, old_key_id: str, sealed: tuple[bytes, str]
    ) -> bool: ...
