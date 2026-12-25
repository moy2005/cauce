"""Filas «dato = valor» en lugar de JSON, para quien no programa.

Un objeto se edita como una fila por dato. El valor se escribe tal cual: `255` es un número,
`true` es sí, y lo demás es texto. Si un texto se confundiría con otra cosa (por ejemplo el
texto «255»), se muestra entre comillas. Ida y vuelta no pierde nada.

Con `nested`, los objetos anidados se aplanan con puntos: `{"body": {"total": 3}}` es la fila
`body.total = 3`. Con `strings`, todos los valores son texto (encabezados y parámetros).
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

Row = tuple[str, str]
_DOT = re.compile(r"(?<!\\)\.")


class RowsError(ValueError):
    pass


def _reject(_name: str) -> Any:
    raise ValueError("no es JSON estándar")


def read_value(text: str) -> Any:
    text = text.replace("\r\n", "\n")
    try:
        found = json.loads(text, parse_constant=_reject)
    except (ValueError, RecursionError):
        return text
    # «1.10» o «1e5» no son la forma normal de un número: se quedan como texto, tal cual.
    if isinstance(found, int | float) and json.dumps(found) != text:
        return text
    return found


def show_value(value: Any) -> str:
    if isinstance(value, str):
        same = read_value(value)
        return value if isinstance(same, str) and same == value else json.dumps(value)
    return json.dumps(value, ensure_ascii=False)


def _flat(value: Mapping[str, Any], prefix: str = "") -> Iterable[tuple[str, Any]]:
    for key, item in value.items():
        path = prefix + key.replace(".", "\\.")
        if isinstance(item, Mapping) and item:
            yield from _flat(item, path + ".")
        else:
            yield path, item


def to_rows(value: Any, *, nested: bool = False, strings: bool = False) -> list[Row]:
    if not isinstance(value, Mapping):
        return []
    items = _flat(value) if nested else value.items()
    return [(str(k), str(v) if strings else show_value(v)) for k, v in items]


def _put(target: dict[str, Any], path: list[str], value: Any, name: str) -> None:
    *parents, last = path
    for part in parents:
        target = target.setdefault(part, {})
        if not isinstance(target, dict):
            raise RowsError(f"«{name}» choca con otro dato.")
    if last in target:
        raise RowsError(f"«{name}» está dos veces.")
    target[last] = value


def from_rows(
    rows: Iterable[Row], *, nested: bool = False, strings: bool = False
) -> dict[str, Any]:
    """Del formulario al objeto. Una fila sin nada se ignora."""
    found: dict[str, Any] = {}
    for raw, text in rows:
        name = raw.strip()
        if not name:
            if text.strip():
                raise RowsError("Hay un valor sin nombre.")
            continue
        value = text.replace("\r\n", "\n") if strings else read_value(text)
        path = [p.replace("\\.", ".") for p in _DOT.split(name)] if nested else [name]
        _put(found, path, value, name)
    return found
