"""Casos de uso de tablas. Las filas que escriben los flujos entran por `insert_row`."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.audit.api import record_event
from cauce.datastore.application.ports import TableStore
from cauce.datastore.domain.tables import (
    MAX_QUERY_ROWS,
    MAX_TABLES,
    Actions,
    RowInfo,
    TableInfo,
    TableLimitError,
    TableNameTakenError,
    TableNotFoundError,
    check_name,
    check_values,
)
from cauce.shared.api import NotFoundError
from cauce.workspaces.api import Access, Action, authorize

PAGE = 50


def list_tables(access: Access, *, store: TableStore) -> list[TableInfo]:
    authorize(access, Action.TABLES_VIEW)
    return store.list(access.workspace.id)


def get_table(access: Access, table_id: UUID, *, store: TableStore) -> TableInfo:
    authorize(access, Action.TABLES_VIEW)
    found = store.get(access.workspace.id, table_id)
    if found is None:
        raise NotFoundError
    return found


def create_table(
    access: Access, name: str, *, ip: str, now: datetime, store: TableStore
) -> TableInfo:
    authorize(access, Action.TABLES_EDIT)
    clean = check_name(name)
    if store.count(access.workspace.id) >= MAX_TABLES:
        raise TableLimitError
    if store.name_taken(access.workspace.id, clean):
        raise TableNameTakenError
    info = store.create(access.workspace.id, clean, access.user_id, now)
    record_event(
        Actions.CREATED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="table",
        target_id=str(info.id),
        metadata={"name": info.name},
        ip=ip or None,
    )
    return info


def ensure_table(access: Access, name: str, *, ip: str, now: datetime, store: TableStore) -> None:
    """Crea la tabla solo si falta. Para los flujos de ejemplo."""
    authorize(access, Action.TABLES_EDIT)
    if not store.name_taken(access.workspace.id, check_name(name)):
        create_table(access, name, ip=ip, now=now, store=store)


def delete_table(access: Access, table_id: UUID, *, ip: str, store: TableStore) -> None:
    info = get_table(access, table_id, store=store)
    authorize(access, Action.TABLES_EDIT)
    store.delete(access.workspace.id, table_id)
    record_event(
        Actions.DELETED,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="table",
        target_id=str(info.id),
        metadata={"name": info.name, "rows": info.rows},
        ip=ip or None,
    )


def list_rows(
    access: Access, table_id: UUID, *, page: int, store: TableStore
) -> tuple[TableInfo, list[RowInfo]]:
    info = get_table(access, table_id, store=store)
    page = max(page, 1)
    return info, store.rows(access.workspace.id, table_id, (page - 1) * PAGE, PAGE)


def add_row(
    access: Access, table_id: UUID, values: Any, *, now: datetime, store: TableStore
) -> RowInfo:
    info = get_table(access, table_id, store=store)
    authorize(access, Action.TABLES_EDIT)
    return store.insert(access.workspace.id, info.name, check_values(values), now)


def delete_row(access: Access, table_id: UUID, row_id: UUID, *, store: TableStore) -> None:
    get_table(access, table_id, store=store)
    authorize(access, Action.TABLES_EDIT)
    if not store.delete_row(access.workspace.id, table_id, row_id):
        raise NotFoundError


# Para los plugins: sin persona, pero siempre dentro de un espacio.


def insert_row(
    workspace_id: UUID, table: str, values: Any, *, now: datetime, store: TableStore
) -> RowInfo:
    return store.insert(workspace_id, table, check_values(values), now)


def query_rows(
    workspace_id: UUID,
    table: str,
    where: Mapping[str, Any],
    limit: int,
    *,
    store: TableStore,
) -> list[RowInfo]:
    if not isinstance(where, Mapping):
        raise TableNotFoundError("El filtro debe ser un objeto JSON.")
    return store.query(workspace_id, table, where, max(1, min(limit, MAX_QUERY_ROWS)))
