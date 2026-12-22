"""Casos de uso de la bóveda: crear, reemplazar, borrar, listar y usar credenciales.

Nadie, ni el propietario, puede leer el valor de una credencial después de guardarla
(PLAN.md §2). Solo `reveal` la descifra, para el motor, y anota sus secretos para que la
redacción los oculte de logs y salidas.
"""

import json
from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from cauce.audit.api import record_event
from cauce.shared.api import NotFoundError, uuid7
from cauce.shared.domain.redaction import NoSecretScopeError, in_secret_scope, remember_secrets
from cauce.vault.application.ports import Cipher, CredentialStore
from cauce.vault.domain.credentials import Actions, CredentialInfo, context_of
from cauce.vault.domain.errors import (
    CredentialNameTakenError,
    InvalidCredentialError,
    UnknownProviderError,
)
from cauce.vault.domain.providers import Provider, get_provider, hint, secrets_of, validate
from cauce.workspaces.api import Access, Action, authorize

MAX_NAME_LENGTH = 100


def _provider(key: str) -> Provider:
    provider = get_provider(key)
    if provider is None:
        raise UnknownProviderError
    return provider


def _name(value: str) -> str:
    name = " ".join(value.split())
    if not name:
        raise InvalidCredentialError({"name": "Escribe un nombre."})
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidCredentialError({"name": f"Puede tener hasta {MAX_NAME_LENGTH} caracteres."})
    return name


def _encode(values: Mapping[str, str]) -> bytes:
    return json.dumps(dict(values), ensure_ascii=False, sort_keys=True).encode()


def list_credentials(access: Access, *, store: CredentialStore) -> list[CredentialInfo]:
    authorize(access, Action.CREDENTIALS_VIEW)
    return store.list(access.workspace.id)


def get_credential(
    access: Access, credential_id: UUID, *, store: CredentialStore
) -> CredentialInfo:
    authorize(access, Action.CREDENTIALS_VIEW)
    found = store.get(access.workspace.id, credential_id)
    if found is None:
        raise NotFoundError
    return found


def create_credential(
    access: Access,
    name: str,
    provider_key: str,
    values: Mapping[str, str],
    *,
    ip: str,
    now: datetime,
    store: CredentialStore,
    cipher: Cipher,
) -> CredentialInfo:
    authorize(access, Action.CREDENTIALS_EDIT)
    provider = _provider(provider_key)
    clean_name = _name(name)
    clean = validate(provider, values)
    if store.name_taken(access.workspace.id, clean_name):
        raise CredentialNameTakenError
    credential_id = uuid7()
    info = store.create(
        credential_id,
        access.workspace.id,
        clean_name,
        provider.key,
        cipher.seal(_encode(clean), context_of(credential_id)),
        hint(provider, clean),
        access.user_id,
        now,
    )
    _record(Actions.CREATED, access, info, ip)
    return info


def replace_credential(
    access: Access,
    credential_id: UUID,
    name: str,
    values: Mapping[str, str],
    *,
    ip: str,
    now: datetime,
    store: CredentialStore,
    cipher: Cipher,
) -> CredentialInfo:
    """Reemplaza el valor completo. El anterior no se puede recuperar."""
    current = get_credential(access, credential_id, store=store)
    authorize(access, Action.CREDENTIALS_EDIT)
    provider = _provider(current.provider)
    clean_name = _name(name)
    clean = validate(provider, values)
    if store.name_taken(access.workspace.id, clean_name, exclude=credential_id):
        raise CredentialNameTakenError
    info = store.replace(
        access.workspace.id,
        credential_id,
        clean_name,
        cipher.seal(_encode(clean), context_of(credential_id)),
        hint(provider, clean),
        now,
    )
    if info is None:
        raise NotFoundError
    _record(Actions.REPLACED, access, info, ip, before=current.name)
    return info


def delete_credential(
    access: Access, credential_id: UUID, *, ip: str, store: CredentialStore
) -> None:
    current = get_credential(access, credential_id, store=store)
    authorize(access, Action.CREDENTIALS_EDIT)
    if not store.delete(access.workspace.id, credential_id):
        raise NotFoundError
    _record(Actions.DELETED, access, current, ip)


def reveal(
    workspace_id: UUID, credential_id: UUID, *, store: CredentialStore, cipher: Cipher
) -> dict[str, str]:
    return open_credential(workspace_id, credential_id, store=store, cipher=cipher)[1]


def open_credential(
    workspace_id: UUID, credential_id: UUID, *, store: CredentialStore, cipher: Cipher
) -> tuple[str, dict[str, str]]:
    """Descifra para usar en un paso (fase 7). No es para mostrar: no hay vista que lo llame.

    Siempre dentro del espacio dado, así un flujo no puede usar credenciales de otro.
    Se llama dentro de `secret_scope()`: si no, lanza `NoSecretScopeError` antes de descifrar.
    """
    if not in_secret_scope():
        raise NoSecretScopeError("Usa `with secret_scope():` antes de descifrar un secreto.")
    sealed = store.sealed(workspace_id, credential_id)
    if sealed is None:
        raise NotFoundError
    values: dict[str, str] = json.loads(cipher.open(sealed.ciphertext, context_of(sealed.id)))
    remember_secrets(secrets_of(_provider(sealed.provider), values))
    return sealed.provider, values


def _record(action: str, access: Access, info: CredentialInfo, ip: str, **extra: str) -> None:
    record_event(
        action,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="credential",
        target_id=str(info.id),
        metadata={"name": info.name, "provider": info.provider, **extra},
        ip=ip or None,
    )
