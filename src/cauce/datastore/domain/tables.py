"""Tablas internas: colecciones de filas JSON por espacio (PLAN.md §1, función 11)."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.shared.domain.errors import ConflictError, DomainError, NotFoundError

NAME = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
MAX_TABLES = 50
MAX_ROWS = 10_000
MAX_ROW_BYTES = 16 * 1024
MAX_QUERY_ROWS = 100


@dataclass(frozen=True, slots=True)
class TableInfo:
    id: UUID
    name: str
    rows: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RowInfo:
    id: UUID
    values: dict[str, Any]
    created_at: datetime

    def as_output(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "values": self.values,
            "created_at": self.created_at.isoformat(),
        }


class InvalidTableNameError(DomainError):
    code = "invalid_table_name"
    title = "Escribe un nombre con letras o números, de hasta 60 caracteres."
    status = 422


class TableNameTakenError(ConflictError):
    code = "table_name_taken"
    title = "Ya hay una tabla con ese nombre en este espacio."


class TableLimitError(ConflictError):
    code = "table_limit"
    title = f"Un espacio puede tener hasta {MAX_TABLES} tablas."


class TableNotFoundError(NotFoundError):
    code = "table_not_found"
    title = "No existe esa tabla en este espacio."


class TableFullError(ConflictError):
    code = "table_full"
    title = f"La tabla llegó a {MAX_ROWS} filas: borra algunas o usa otra tabla."


class InvalidRowError(DomainError):
    code = "invalid_row"
    title = "Una fila es un objeto JSON de hasta 16 KB."
    status = 422


def check_name(name: str) -> str:
    clean = name.strip()
    if not NAME.fullmatch(clean):
        raise InvalidTableNameError
    return clean


def check_values(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise InvalidRowError
    try:
        size = len(json.dumps(values, ensure_ascii=False).encode())
    except (TypeError, ValueError) as bad:
        raise InvalidRowError from bad
    if size > MAX_ROW_BYTES:
        raise InvalidRowError
    return values


class Actions:
    CREATED = "table.created"
    DELETED = "table.deleted"
