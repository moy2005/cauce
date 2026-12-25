"""Datos que un paso puede usar: los que entregan los pasos anteriores.

El editor los ofrece como botones, para que nadie tenga que escribir la expresión de memoria.
Solo se sugiere lo que se conoce sin ejecutar nada; del resto se ofrece el resultado completo.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from cauce.plugins.api import TRIGGER
from cauce.shared.api import step_name
from cauce.workflows.domain.definition import Definition, NodeSpec

MAX_ITEMS = 30
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_OUTPUTS: dict[str, tuple[tuple[str, str], ...]] = {
    "condition": (("La respuesta (sí o no)", "result"),),
    "http_request": (("Lo que respondió", "body"), ("Código de respuesta", "status")),
    "send_email": (("Cuántas personas", "recipients"),),
    "datastore_query": (("Las filas", "rows"), ("Cuántas filas", "count")),
    "github_issue": (("Dirección del aviso", "url"), ("Número", "number")),
}
# Pasos cuyo resultado son los datos que se escribieron en ellos
_ECHO = {"transform": "output", "set_variables": "values", "datastore_insert": "values"}


@dataclass(frozen=True, slots=True)
class Hint:
    label: str
    code: str  # sin llaves


@dataclass(frozen=True, slots=True)
class HintGroup:
    step: str
    items: tuple[Hint, ...]


def _leaves(value: Mapping[str, Any], path: str) -> Iterable[Hint]:
    for name, item in value.items():
        if not _NAME.fullmatch(name):
            continue
        if isinstance(item, Mapping) and item:
            yield from _leaves(item, f"{path}.{name}")
        else:
            yield Hint(step_name(name), f"{path}.{name}")


def _of(node: NodeSpec) -> tuple[Hint, ...]:
    if node.plugin == TRIGGER:
        sample = node.config.get("sample")
        found = tuple(_leaves(sample, "trigger")) if isinstance(sample, Mapping) else ()
        return found[:MAX_ITEMS] or (Hint("Todo lo que llegó", "trigger"),)
    path = f"nodes.{node.key}.output"
    if node.plugin in _ECHO:
        written = node.config.get(_ECHO[node.plugin])
        found = tuple(_leaves(written, path)) if isinstance(written, Mapping) else ()
        return found[:MAX_ITEMS] or (Hint("Todo el resultado", path),)
    known = _OUTPUTS.get(node.plugin, ())
    return tuple(Hint(label, f"{path}.{name}") for label, name in known)


def hints_for(definition: Definition, keys: Iterable[str]) -> list[HintGroup]:
    """Sugerencias de los pasos `keys`, en el orden del flujo."""
    wanted = set(keys)
    groups = [HintGroup(step_name(n.key), _of(n)) for n in definition.nodes if n.key in wanted]
    return [group for group in groups if group.items]
