"""Única entrada pública del módulo `datastore` para los demás módulos."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.utils import timezone

from cauce.datastore.application import tables
from cauce.datastore.domain.tables import MAX_QUERY_ROWS, InvalidRowError, TableFullError
from cauce.datastore.domain.tables import TableNotFoundError as TableNotFoundError
from cauce.datastore.interface import deps


def insert_row(workspace_id: UUID, table: str, values: Any) -> dict[str, Any]:
    """Agrega una fila a una tabla del espacio. Para el plugin `datastore_insert`."""
    return tables.insert_row(
        workspace_id, table, values, now=timezone.now(), store=deps.store
    ).as_output()


def query_rows(
    workspace_id: UUID, table: str, where: Mapping[str, Any], limit: int
) -> list[dict[str, Any]]:
    """Filas más recientes cuyos valores contienen `where`. Para `datastore_query`."""
    rows = tables.query_rows(workspace_id, table, where, limit, store=deps.store)
    return [row.as_output() for row in rows]


__all__ = [
    "MAX_QUERY_ROWS",
    "InvalidRowError",
    "TableFullError",
    "TableNotFoundError",
    "insert_row",
    "query_rows",
]
