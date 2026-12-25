"""Pantallas de tablas internas."""

import json
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.datastore.application import tables
from cauce.datastore.domain.tables import (
    MAX_ROWS,
    MAX_TABLES,
    NAME,
    InvalidRowError,
    InvalidTableNameError,
    TableFullError,
    TableInfo,
    TableLimitError,
    TableNameTakenError,
)
from cauce.datastore.interface import deps
from cauce.shared.api import NotFoundError, RowsError, from_rows, key_of
from cauce.shared.interface.request_meta import client_ip
from cauce.workspaces.api import Access, Action, workspace_view

MAX_COLUMNS = 5
MAX_KEPT = 20_000  # letras que se conservan en la sesión tras un error


def _go(access: Access, table_id: UUID | None = None) -> HttpResponse:
    if table_id is None:
        return redirect(reverse("datastore:tables", kwargs={"slug": access.workspace.slug}))
    return redirect(
        reverse("datastore:table", kwargs={"slug": access.workspace.slug, "table_id": table_id})
    )


def _table(access: Access, table_id: UUID) -> TableInfo:
    try:
        return tables.get_table(access, table_id, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing


def _list(request: HttpRequest, access: Access, *, name: str = "", error: str = "") -> HttpResponse:
    context = {
        "access": access,
        "items": tables.list_tables(access, store=deps.store),
        "can_edit": access.can(Action.TABLES_EDIT),
        "name": name,
        "error": error,
        "max_tables": MAX_TABLES,
        "max_rows": MAX_ROWS,
    }
    return render(request, "datastore/tables.html", context, status=422 if error else 200)


@workspace_view(Action.TABLES_VIEW)
def table_list(request: HttpRequest, access: Access) -> HttpResponse:
    return _list(request, access)


def _name(written: str) -> str:
    """«Clientes nuevos» se guarda como `clientes_nuevos`. Una clave válida queda igual."""
    return written if NAME.fullmatch(written.strip()) else key_of(written) or written


@workspace_view(Action.TABLES_EDIT, methods=("POST",))
def new_table(request: HttpRequest, access: Access) -> HttpResponse:
    name = request.POST.get("name", "")
    try:
        info = tables.create_table(
            access, _name(name), ip=client_ip(request), now=timezone.now(), store=deps.store
        )
    except (InvalidTableNameError, TableNameTakenError, TableLimitError) as problem:
        return _list(request, access, name=name, error=problem.detail)
    messages.success(request, f"Creamos la tabla «{info.name}».")
    return _go(access, info.id)


@workspace_view(Action.TABLES_VIEW)
def table_detail(request: HttpRequest, access: Access, table_id: UUID) -> HttpResponse:
    page = int(request.GET.get("pagina", "1")) if request.GET.get("pagina", "1").isdigit() else 1
    try:
        info, rows = tables.list_rows(access, table_id, page=page, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing
    # PostgreSQL no guarda el orden de las claves JSON: se muestran en orden alfabético.
    columns = sorted({key for row in rows for key in row.values})
    shown = columns[:MAX_COLUMNS]
    context = {
        "access": access,
        "table": info,
        "columns": shown,
        "hidden_columns": len(columns) - len(shown),
        "rows": [
            {
                "row": row,
                "cells": [_cell(row.values.get(c)) for c in shown],
                "all": [(name, _cell(row.values[name])) for name in sorted(row.values)],
            }
            for row in rows
        ],
        "page": page,
        "has_next": page * tables.PAGE < info.rows,
        "can_edit": access.can(Action.TABLES_EDIT),
        # Al agregar otra fila, los nombres de las columnas ya vienen escritos.
        "new_row": request.session.pop("datastore_new_row", None)
        or [*((name, "") for name in columns), *([("", "")] * (1 if columns else 2))],
    }
    return render(request, "datastore/table.html", context)


def _posted_values(raw: str, pairs: list[tuple[str, str]]) -> Any:
    """La fila escrita dato por dato. También se acepta `values`, la fila completa en JSON."""
    if raw.strip():
        return json.loads(raw)
    found = from_rows((name, value) for name, value in pairs if value.strip())
    if not found:
        raise InvalidRowError
    return found


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


@workspace_view(Action.TABLES_EDIT, methods=("POST",))
def add_row(request: HttpRequest, access: Access, table_id: UUID) -> HttpResponse:
    _table(access, table_id)
    pairs = list(zip(request.POST.getlist("dato"), request.POST.getlist("valor"), strict=False))
    try:
        values = _posted_values(request.POST.get("values", ""), pairs)
        tables.add_row(access, table_id, values, now=timezone.now(), store=deps.store)
    except (ValueError, RecursionError, InvalidRowError) as problem:
        if sum(len(name) + len(value) for name, value in pairs) < MAX_KEPT:
            request.session["datastore_new_row"] = pairs
        messages.error(
            request,
            str(problem)
            if isinstance(problem, RowsError)
            else "Escribe al menos un dato. La fila puede pesar hasta 16 KB.",
        )
    except TableFullError as problem:
        messages.error(request, problem.detail)
    else:
        messages.success(request, "Agregamos la fila.")
    return _go(access, table_id)


@workspace_view(Action.TABLES_EDIT, methods=("POST",))
def delete_row(request: HttpRequest, access: Access, table_id: UUID, row_id: UUID) -> HttpResponse:
    try:
        tables.delete_row(access, table_id, row_id, store=deps.store)
    except NotFoundError as missing:
        raise Http404 from missing
    messages.success(request, "Borramos la fila.")
    return _go(access, table_id)


@workspace_view(Action.TABLES_EDIT, methods=("POST",))
def delete_table(request: HttpRequest, access: Access, table_id: UUID) -> HttpResponse:
    info = _table(access, table_id)
    tables.delete_table(access, table_id, ip=client_ip(request), store=deps.store)
    messages.success(request, f"Borramos la tabla «{info.name}» con sus {info.rows} filas.")
    return _go(access)
