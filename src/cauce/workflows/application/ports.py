import builtins
from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from cauce.workflows.domain.definition import Definition
from cauce.workflows.domain.workflows import VersionInfo, WorkflowInfo
from cauce.workspaces.api import Access

# Recibe la definición vigente (borrador, o copia de la publicada) y devuelve la nueva.
Change = Callable[[Definition], Definition]
# Recibe el borrador y la huella de la versión actual; lanza si no se puede publicar.
PublishCheck = Callable[[Definition, str | None], str]


class WorkflowStore(Protocol):
    def list(self, workspace_id: UUID) -> list[WorkflowInfo]: ...
    def get(self, workspace_id: UUID, workflow_id: UUID) -> WorkflowInfo | None: ...
    def name_taken(self, workspace_id: UUID, name: str, *, exclude: UUID | None = None) -> bool: ...
    def create(
        self, workspace_id: UUID, name: str, created_by: UUID, now: datetime, start: Definition
    ) -> WorkflowInfo: ...
    def working_definition(self, workspace_id: UUID, workflow_id: UUID) -> Definition | None: ...
    def edit(
        self, workspace_id: UUID, workflow_id: UUID, change: Change, now: datetime
    ) -> Definition | None: ...
    def discard_draft(self, workspace_id: UUID, workflow_id: UUID) -> bool: ...
    def publish(
        self,
        workspace_id: UUID,
        workflow_id: UUID,
        check: PublishCheck,
        user_id: UUID,
        now: datetime,
    ) -> VersionInfo | None: ...
    def versions(self, workspace_id: UUID, workflow_id: UUID) -> builtins.list[VersionInfo]: ...
    def version(
        self, workspace_id: UUID, workflow_id: UUID, number: int
    ) -> tuple[VersionInfo, Definition] | None: ...
    def rename(self, workspace_id: UUID, workflow_id: UUID, name: str, now: datetime) -> bool: ...
    def set_status(
        self, workspace_id: UUID, workflow_id: UUID, status: str, now: datetime
    ) -> bool: ...
    def delete(self, workspace_id: UUID, workflow_id: UUID) -> bool: ...


class EnsureTable(Protocol):
    def __call__(self, access: Access, name: str, *, ip: str) -> None: ...


class CredentialLookup(Protocol):
    def providers(self, workspace_id: UUID, ids: set[UUID]) -> dict[UUID, str]: ...
    def names(self, workspace_id: UUID, ids: set[UUID]) -> dict[UUID, str]: ...
