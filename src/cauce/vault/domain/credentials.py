from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CredentialInfo:
    """Lo único que se muestra de una credencial: nunca su valor."""

    id: UUID
    name: str
    provider: str
    hint: str
    key_id: str
    created_by: UUID | None
    created_at: datetime
    replaced_at: datetime


@dataclass(frozen=True, slots=True)
class SealedCredential:
    id: UUID
    provider: str
    ciphertext: bytes
    key_id: str


def context_of(credential_id: UUID) -> str:
    """Va dentro del cifrado: el cifrado de una fila no abre en otra."""
    return f"credential:{credential_id}"


class Actions:
    CREATED = "credential.created"
    REPLACED = "credential.replaced"
    DELETED = "credential.deleted"
    RESEALED = "credential.resealed"
