"""Implementación con el ORM del puerto `CredentialStore`. Toda consulta va por espacio."""

import builtins
from collections.abc import Iterator
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import RestrictedError
from django.db.models.functions import Lower

from cauce.vault.domain.credentials import CredentialInfo, SealedCredential
from cauce.vault.domain.errors import CredentialInUseError
from cauce.vault.infrastructure.models import Credential


def _info(row: Credential) -> CredentialInfo:
    return CredentialInfo(
        id=row.id,
        name=row.name,
        provider=row.provider,
        hint=row.hint,
        key_id=row.key_id,
        created_by=row.created_by_id,
        created_at=row.created_at,
        replaced_at=row.replaced_at,
    )


def _sealed(row: Credential) -> SealedCredential:
    return SealedCredential(row.id, row.provider, bytes(row.ciphertext), row.key_id)


class DjangoCredentialStore:
    def list(self, workspace_id: UUID) -> list[CredentialInfo]:
        rows = (
            Credential.objects.for_workspace(workspace_id)
            .defer("ciphertext")
            .order_by(Lower("name"))
        )
        return [_info(row) for row in rows]

    def get(self, workspace_id: UUID, credential_id: UUID) -> CredentialInfo | None:
        row = (
            Credential.objects.for_workspace(workspace_id)
            .defer("ciphertext")
            .filter(id=credential_id)
            .first()
        )
        return _info(row) if row else None

    def sealed(self, workspace_id: UUID, credential_id: UUID) -> SealedCredential | None:
        row = Credential.objects.for_workspace(workspace_id).filter(id=credential_id).first()
        return _sealed(row) if row else None

    def name_taken(self, workspace_id: UUID, name: str, *, exclude: UUID | None = None) -> bool:
        query = Credential.objects.for_workspace(workspace_id).filter(name__iexact=name)
        if exclude:
            query = query.exclude(id=exclude)
        return query.exists()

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
    ) -> CredentialInfo:
        row = Credential.objects.create(
            id=credential_id,
            workspace_id=workspace_id,
            name=name,
            provider=provider,
            ciphertext=sealed[0],
            key_id=sealed[1],
            hint=hint,
            created_by_id=created_by,
            created_at=now,
            replaced_at=now,
        )
        return _info(row)

    @transaction.atomic
    def replace(
        self,
        workspace_id: UUID,
        credential_id: UUID,
        name: str,
        sealed: tuple[bytes, str],
        hint: str,
        now: datetime,
    ) -> CredentialInfo | None:
        updated = (
            Credential.objects.for_workspace(workspace_id)
            .filter(id=credential_id)
            .update(name=name, ciphertext=sealed[0], key_id=sealed[1], hint=hint, replaced_at=now)
        )
        return self.get(workspace_id, credential_id) if updated else None

    def delete(self, workspace_id: UUID, credential_id: UUID) -> bool:
        rows = Credential.objects.for_workspace(workspace_id).filter(id=credential_id)
        try:
            with transaction.atomic():
                deleted, _ = rows.delete()
        except RestrictedError as in_use:
            raise CredentialInUseError from in_use
        return deleted > 0

    def summaries(
        self, workspace_id: UUID, *, ids: set[UUID] | None = None, providers: set[str] | None = None
    ) -> builtins.list[tuple[UUID, str, str]]:
        """(id, nombre, proveedor) sin tocar el cifrado: para elegir credencial en un paso."""
        query = Credential.objects.for_workspace(workspace_id)
        if ids is not None:
            query = query.filter(id__in=ids)
        if providers is not None:
            query = query.filter(provider__in=providers)
        return list(query.order_by(Lower("name")).values_list("id", "name", "provider"))

    def count_stale(self, primary_key_id: str, workspace_id: UUID | None = None) -> int:
        query = Credential.objects.exclude(key_id=primary_key_id)
        if workspace_id:
            query = query.for_workspace(workspace_id)
        return query.count()

    def stale(
        self, primary_key_id: str, workspace_id: UUID | None = None, *, batch: int = 200
    ) -> Iterator[SealedCredential]:
        """Por lotes ordenados por id, sin cargar todo en memoria."""
        last: UUID | None = None
        while True:
            query = Credential.objects.exclude(key_id=primary_key_id)
            if workspace_id:
                query = query.for_workspace(workspace_id)
            if last:
                query = query.filter(id__gt=last)
            rows = list(query.order_by("id")[:batch])
            if not rows:
                return
            for row in rows:
                yield _sealed(row)
            last = rows[-1].id

    def ciphertexts(self) -> Iterator[tuple[UUID, bytes | memoryview]]:
        rows = Credential.objects.values_list("id", "ciphertext")
        yield from rows.iterator(chunk_size=200)

    def swap_ciphertext(
        self, credential_id: UUID, old_key_id: str, sealed: tuple[bytes, str]
    ) -> bool:
        return (
            Credential.objects.filter(id=credential_id, key_id=old_key_id).update(
                ciphertext=sealed[0], key_id=sealed[1]
            )
            == 1
        )
