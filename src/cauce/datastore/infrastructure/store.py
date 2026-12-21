import builtins
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Count
from django.db.models.functions import Lower

from cauce.datastore.domain.tables import (
    MAX_ROWS,
    RowInfo,
    TableFullError,
    TableInfo,
    TableNotFoundError,
)
from cauce.datastore.infrastructure.models import DataRow, DataTable


def _table(row: DataTable) -> TableInfo:
    return TableInfo(row.id, row.name, getattr(row, "row_count", 0), row.created_at)


def _row(row: DataRow) -> RowInfo:
    return RowInfo(row.id, row.values, row.created_at)


class DjangoTableStore:
    def _tables(self, workspace_id: UUID):  # type: ignore[no-untyped-def]
        return DataTable.objects.for_workspace(workspace_id).annotate(row_count=Count("rows"))

    def list(self, workspace_id: UUID) -> builtins.list[TableInfo]:
        return [_table(t) for t in self._tables(workspace_id).order_by(Lower("name"))]

    def get(self, workspace_id: UUID, table_id: UUID) -> TableInfo | None:
        row = self._tables(workspace_id).filter(id=table_id).first()
        return _table(row) if row else None

    def count(self, workspace_id: UUID) -> int:
        return DataTable.objects.for_workspace(workspace_id).count()

    def name_taken(self, workspace_id: UUID, name: str) -> bool:
        return DataTable.objects.for_workspace(workspace_id).filter(name__iexact=name).exists()

    def create(self, workspace_id: UUID, name: str, created_by: UUID, now: datetime) -> TableInfo:
        row = DataTable.objects.create(
            workspace_id=workspace_id, name=name, created_by_id=created_by, created_at=now
        )
        return TableInfo(row.id, row.name, 0, row.created_at)

    def delete(self, workspace_id: UUID, table_id: UUID) -> bool:
        deleted, _ = DataTable.objects.for_workspace(workspace_id).filter(id=table_id).delete()
        return deleted > 0

    def rows(
        self, workspace_id: UUID, table_id: UUID, offset: int, limit: int
    ) -> builtins.list[RowInfo]:
        query = DataRow.objects.filter(table__workspace_id=workspace_id, table_id=table_id)
        return [_row(r) for r in query.order_by("-created_at", "-id")[offset : offset + limit]]

    def delete_row(self, workspace_id: UUID, table_id: UUID, row_id: UUID) -> bool:
        deleted, _ = DataRow.objects.filter(
            table__workspace_id=workspace_id, table_id=table_id, id=row_id
        ).delete()
        return deleted > 0

    @transaction.atomic
    def insert(
        self, workspace_id: UUID, name: str, values: dict[str, Any], now: datetime
    ) -> RowInfo:
        table = (
            DataTable.objects.for_workspace(workspace_id)
            .select_for_update()
            .filter(name__iexact=name)
            .first()
        )
        if table is None:
            raise TableNotFoundError(f"No existe la tabla «{name}» en este espacio.")
        if DataRow.objects.filter(table=table).count() >= MAX_ROWS:
            raise TableFullError
        return _row(DataRow.objects.create(table=table, values=values, created_at=now))

    def query(
        self, workspace_id: UUID, name: str, where: Mapping[str, Any], limit: int
    ) -> builtins.list[RowInfo]:
        table = DataTable.objects.for_workspace(workspace_id).filter(name__iexact=name).first()
        if table is None:
            raise TableNotFoundError(f"No existe la tabla «{name}» en este espacio.")
        rows = DataRow.objects.filter(table=table)
        if where:
            rows = rows.filter(values__contains=dict(where))
        return [_row(r) for r in rows.order_by("-created_at", "-id")[:limit]]
