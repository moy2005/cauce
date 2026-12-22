from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from cauce.workflows.domain.definition import Definition

STATUSES = ("draft", "active", "paused", "archived")
MAX_NAME_LENGTH = 100
MAX_WORKFLOWS = 200  # por espacio


@dataclass(frozen=True, slots=True)
class WorkflowInfo:
    id: UUID
    name: str
    status: str
    current_version: int | None
    has_draft: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class VersionInfo:
    number: int
    published_at: datetime
    published_by: UUID | None
    definition_hash: str


class Actions:
    CREATED = "workflow.created"
    RENAMED = "workflow.renamed"
    PUBLISHED = "workflow.published"
    DRAFT_DISCARDED = "workflow.draft_discarded"
    ARCHIVED = "workflow.archived"
    RESTORED = "workflow.restored"
    PAUSED = "workflow.paused"
    RESUMED = "workflow.resumed"
    DELETED = "workflow.deleted"


@dataclass(frozen=True, slots=True)
class RunnableVersion:
    """Una versión publicada, lista para ejecutarse. Es inmutable: se puede guardar en caché."""

    version_id: UUID
    workflow_id: UUID
    workspace_id: UUID
    number: int
    workflow_name: str
    max_concurrency: int
    definition: Definition
