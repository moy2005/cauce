"""Implementación con el ORM del puerto `WorkflowStore`. Toda consulta va por espacio."""

import builtins
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, Max, OuterRef
from django.db.models.functions import Lower

from cauce.workflows.application.ports import Change, PublishCheck
from cauce.workflows.domain.definition import Definition, EdgeSpec, NodeSpec
from cauce.workflows.domain.workflows import RunnableVersion, VersionInfo, WorkflowInfo
from cauce.workflows.infrastructure.models import Edge, Node, Workflow, WorkflowVersion


def _info(row: Workflow) -> WorkflowInfo:
    return WorkflowInfo(
        id=row.id,
        name=row.name,
        status=row.status,
        current_version=row.current_version.number if row.current_version else None,
        has_draft=bool(getattr(row, "has_draft", False)),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _version_info(row: WorkflowVersion) -> VersionInfo:
    assert row.number is not None  # noqa: S101
    assert row.published_at is not None  # noqa: S101
    return VersionInfo(row.number, row.published_at, row.published_by_id, row.definition_hash)


def _runnable(row: WorkflowVersion) -> RunnableVersion:
    assert row.number is not None  # noqa: S101
    return RunnableVersion(
        version_id=row.id,
        workflow_id=row.workflow_id,
        workspace_id=row.workflow.workspace_id,
        number=row.number,
        workflow_name=row.workflow.name,
        max_concurrency=row.workflow.max_concurrency,
        definition=_load(row),
    )


def _load(version: WorkflowVersion) -> Definition:
    nodes = tuple(
        NodeSpec(
            key=n.key,
            plugin=n.plugin,
            config=n.config,
            credential_id=n.credential_id,
            on_error=n.on_error,
            retry_max=n.retry_max,
            timeout_s=n.timeout_s,
        )
        for n in Node.objects.filter(version=version).order_by("position", "key")
    )
    edges = tuple(
        EdgeSpec(e.source_key, e.target_key, e.kind, e.condition)
        for e in Edge.objects.filter(version=version).order_by("source_key", "target_key", "kind")
    )
    return Definition(nodes, edges)


def _write(version: WorkflowVersion, definition: Definition) -> None:
    Edge.objects.filter(version=version).delete()
    Node.objects.filter(version=version).delete()
    Node.objects.bulk_create(
        Node(
            version=version,
            key=n.key,
            plugin=n.plugin,
            config=dict(n.config),
            credential_id=n.credential_id,
            on_error=n.on_error,
            retry_max=n.retry_max,
            timeout_s=n.timeout_s,
            position=i,
        )
        for i, n in enumerate(definition.nodes)
    )
    Edge.objects.bulk_create(
        Edge(
            version=version,
            source_key=e.source,
            target_key=e.target,
            kind=e.kind,
            condition=e.condition,
        )
        for e in definition.edges
    )


class DjangoWorkflowStore:
    def _rows(self, workspace_id: UUID):  # type: ignore[no-untyped-def]
        drafts = WorkflowVersion.objects.filter(workflow=OuterRef("pk"), published_at__isnull=True)
        return (
            Workflow.objects.for_workspace(workspace_id)
            .select_related("current_version")
            .annotate(has_draft=Exists(drafts))
        )

    def list(self, workspace_id: UUID) -> list[WorkflowInfo]:
        return [_info(row) for row in self._rows(workspace_id).order_by(Lower("name"))]

    def get(self, workspace_id: UUID, workflow_id: UUID) -> WorkflowInfo | None:
        row = self._rows(workspace_id).filter(id=workflow_id).first()
        return _info(row) if row else None

    def count(self, workspace_id: UUID) -> int:
        return Workflow.objects.filter(workspace_id=workspace_id).count()

    def name_taken(self, workspace_id: UUID, name: str, *, exclude: UUID | None = None) -> bool:
        query = Workflow.objects.for_workspace(workspace_id).filter(name__iexact=name)
        return (query.exclude(id=exclude) if exclude else query).exists()

    @transaction.atomic
    def create(
        self, workspace_id: UUID, name: str, created_by: UUID, now: datetime, start: Definition
    ) -> WorkflowInfo:
        row = Workflow.objects.create(
            workspace_id=workspace_id,
            name=name,
            created_by_id=created_by,
            created_at=now,
            updated_at=now,
        )
        _write(WorkflowVersion.objects.create(workflow=row, created_at=now), start)
        info = self.get(workspace_id, row.id)
        assert info is not None  # noqa: S101
        return info

    def _locked(self, workspace_id: UUID, workflow_id: UUID) -> Workflow | None:
        return (
            Workflow.objects.for_workspace(workspace_id)
            .select_for_update()
            .filter(id=workflow_id)
            .first()
        )

    def working_definition(self, workspace_id: UUID, workflow_id: UUID) -> Definition | None:
        """El borrador si existe; si no, la versión publicada (de ahí parte el próximo)."""
        row = Workflow.objects.for_workspace(workspace_id).filter(id=workflow_id).first()
        if row is None:
            return None
        draft = row.versions.filter(published_at__isnull=True).first()
        if draft:
            return _load(draft)
        return _load(row.current_version) if row.current_version else Definition()

    @transaction.atomic
    def edit(
        self, workspace_id: UUID, workflow_id: UUID, change: Change, now: datetime
    ) -> Definition | None:
        """Unidad de trabajo: bloquea el flujo, aplica el cambio y guarda el borrador."""
        row = self._locked(workspace_id, workflow_id)
        if row is None:
            return None
        draft = row.versions.filter(published_at__isnull=True).first()
        if draft:
            base = _load(draft)
        else:
            base = _load(row.current_version) if row.current_version else Definition()
            draft = WorkflowVersion.objects.create(workflow=row, created_at=now)
        updated = change(base)
        _write(draft, updated)
        Workflow.objects.filter(id=row.id).update(updated_at=now)
        return updated

    @transaction.atomic
    def discard_draft(self, workspace_id: UUID, workflow_id: UUID) -> bool:
        row = self._locked(workspace_id, workflow_id)
        if row is None or row.current_version is None:
            return False
        deleted, _ = row.versions.filter(published_at__isnull=True).delete()
        return deleted > 0

    @transaction.atomic
    def publish(
        self,
        workspace_id: UUID,
        workflow_id: UUID,
        check: PublishCheck,
        user_id: UUID,
        now: datetime,
    ) -> VersionInfo | None:
        row = self._locked(workspace_id, workflow_id)
        if row is None:
            return None
        draft = row.versions.filter(published_at__isnull=True).first()
        current_hash = row.current_version.definition_hash if row.current_version else None
        digest = check(_load(draft) if draft else Definition(), current_hash)
        assert draft is not None  # noqa: S101 - `check` rechaza publicar sin borrador
        last = row.versions.aggregate(last=Max("number"))["last"] or 0
        draft.number = last + 1
        draft.published_at = now
        draft.published_by_id = user_id
        draft.definition_hash = digest
        draft.save(update_fields=["number", "published_at", "published_by", "definition_hash"])
        status = row.status if row.status in {"archived", "paused"} else "active"
        Workflow.objects.filter(id=row.id).update(
            current_version=draft, status=status, updated_at=now
        )
        return _version_info(draft)

    def versions(self, workspace_id: UUID, workflow_id: UUID) -> builtins.list[VersionInfo]:
        rows = WorkflowVersion.objects.filter(
            workflow__workspace_id=workspace_id, workflow_id=workflow_id, published_at__isnull=False
        ).order_by("-number")
        return [_version_info(row) for row in rows]

    def version(
        self, workspace_id: UUID, workflow_id: UUID, number: int
    ) -> tuple[VersionInfo, Definition] | None:
        row = WorkflowVersion.objects.filter(
            workflow__workspace_id=workspace_id, workflow_id=workflow_id, number=number
        ).first()
        return (_version_info(row), _load(row)) if row else None

    def runnable(self, version_id: UUID) -> RunnableVersion | None:
        row = (
            WorkflowVersion.objects.select_related("workflow")
            .filter(id=version_id, published_at__isnull=False)
            .first()
        )
        return _runnable(row) if row else None

    def current_runnable(self, workspace_id: UUID, workflow_id: UUID) -> RunnableVersion | None:
        row = (
            WorkflowVersion.objects.select_related("workflow")
            .filter(
                workflow__workspace_id=workspace_id,
                workflow_id=workflow_id,
                published_at__isnull=False,
            )
            .order_by("-number")
            .first()
        )
        return _runnable(row) if row else None

    def latest_runnable(self, workflow_id: UUID) -> RunnableVersion | None:
        row = (
            WorkflowVersion.objects.select_related("workflow")
            .filter(workflow_id=workflow_id, published_at__isnull=False)
            .order_by("-number")
            .first()
        )
        return _runnable(row) if row else None

    def rename(self, workspace_id: UUID, workflow_id: UUID, name: str, now: datetime) -> bool:
        return (
            Workflow.objects.for_workspace(workspace_id)
            .filter(id=workflow_id)
            .update(name=name, updated_at=now)
            == 1
        )

    def set_status(self, workspace_id: UUID, workflow_id: UUID, status: str, now: datetime) -> bool:
        return (
            Workflow.objects.for_workspace(workspace_id)
            .filter(id=workflow_id)
            .update(status=status, updated_at=now)
            == 1
        )

    def delete(self, workspace_id: UUID, workflow_id: UUID) -> bool:
        rows = Workflow.objects.for_workspace(workspace_id).filter(id=workflow_id)
        with transaction.atomic():
            # En el mismo orden que `edit` (flujo y luego versiones), o se bloquean entre sí.
            rows.select_for_update().first()
            deleted, _ = rows.delete()
        return deleted > 0
