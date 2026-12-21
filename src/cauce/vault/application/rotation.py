"""Recifrar con la llave principal lo que se cifró con una anterior (rotación sin pérdida).

Procedimiento completo en docs/operacion/rotar-llaves.md.
"""

from dataclasses import dataclass, field
from uuid import UUID

from cauce.audit.api import record_event
from cauce.shared.api import DecryptionError
from cauce.vault.application.ports import Cipher, CredentialStore
from cauce.vault.domain.credentials import Actions, context_of
from cauce.workspaces.api import Access, Action, authorize


@dataclass(slots=True)
class ResealResult:
    done: int = 0
    # Ninguna llave las abre: se dejan intactas y se informan, sin detener a las demás.
    unreadable: list[UUID] = field(default_factory=list)


def reseal_stale(
    store: CredentialStore, cipher: Cipher, workspace_id: UUID | None = None
) -> ResealResult:
    """Se puede repetir sin riesgo: solo toca lo que no usa la llave principal."""
    result = ResealResult()
    for sealed in store.stale(cipher.primary_id, workspace_id):
        try:
            plaintext = cipher.open(sealed.ciphertext, context_of(sealed.id))
        except DecryptionError:
            result.unreadable.append(sealed.id)
            continue
        fresh = cipher.seal(plaintext, context_of(sealed.id))
        # Solo si nadie la reemplazó mientras tanto (compara la llave anterior).
        if store.swap_ciphertext(sealed.id, sealed.key_id, fresh):
            result.done += 1
    return result


def count_stale(access: Access, *, store: CredentialStore, cipher: Cipher) -> int:
    authorize(access, Action.CREDENTIALS_ROTATE_KEYS)
    return store.count_stale(cipher.primary_id, access.workspace.id)


def reseal_workspace(
    access: Access, *, ip: str, store: CredentialStore, cipher: Cipher
) -> ResealResult:
    authorize(access, Action.CREDENTIALS_ROTATE_KEYS)
    result = reseal_stale(store, cipher, access.workspace.id)
    if result.done or result.unreadable:
        record_event(
            Actions.RESEALED,
            workspace_id=access.workspace.id,
            actor_id=access.user_id,
            target_type="workspace",
            target_id=str(access.workspace.id),
            metadata={
                "count": result.done,
                "unreadable": len(result.unreadable),
                "key_id": cipher.primary_id,
            },
            ip=ip or None,
        )
    return result
