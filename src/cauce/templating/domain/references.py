"""Qué pasos cita una plantilla, sin ejecutarla (PLAN.md §6, «análisis estático al publicar»).

Se recorre el árbol de Jinja2: `{{ nodes.obtener_usuario.output.email }}` cita
`obtener_usuario`. Una cita dinámica (`nodes[variable]`) no se puede comprobar antes de
correr, así que no se permite. El sandbox que las ejecuta llega en la fase 6.
"""

from collections.abc import Iterator
from typing import Any

from jinja2 import Environment, TemplateSyntaxError, nodes

MAX_TEMPLATE_LENGTH = 8 * 1024
ROOT = "nodes"

# Solo analiza: nunca renderiza. `autoescape` da igual aquí.
_ENV = Environment(autoescape=False)  # noqa: S701 # nosemgrep: incorrect-autoescape-disabled


class TemplateProblemError(ValueError):
    """La plantilla no se puede analizar: sintaxis o cita dinámica."""


def _children(node: nodes.Node) -> Iterator[nodes.Node]:
    yield from node.iter_child_nodes()


def _walk(node: nodes.Node, found: set[str]) -> None:
    if isinstance(node, nodes.Getattr) and _is_root(node.node):
        found.add(node.attr)
        return
    if isinstance(node, nodes.Getitem) and _is_root(node.node):
        if isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
            found.add(node.arg.value)
            return
        raise TemplateProblemError(
            "Cita los pasos por su clave fija: nodes.clave, no nodes[variable]."
        )
    if _is_root(node):
        raise TemplateProblemError("Usa nodes.<clave_del_paso>, no «nodes» solo.")
    for child in _children(node):
        _walk(child, found)


def _is_root(node: nodes.Node) -> bool:
    return isinstance(node, nodes.Name) and node.name == ROOT


def _parse(source: str) -> nodes.Template:
    if len(source) > MAX_TEMPLATE_LENGTH:
        raise TemplateProblemError(f"La plantilla pasa de {MAX_TEMPLATE_LENGTH // 1024} KB.")
    try:
        return _ENV.parse(source)
    except TemplateSyntaxError as error:
        raise TemplateProblemError(
            f"Plantilla inválida (línea {error.lineno}): {error.message}"
        ) from error


def template_references(source: str) -> frozenset[str]:
    """Claves de los pasos que cita un texto con `{{ }}` o `{% %}`."""
    if "{{" not in source and "{%" not in source:
        return frozenset()
    found: set[str] = set()
    _walk(_parse(source), found)
    return frozenset(found)


def expression_references(expression: str) -> frozenset[str]:
    """Para condiciones de arista: una expresión sin llaves, como `nodes.a.output.ok`."""
    if not expression.strip():
        return frozenset()
    if "{{" in expression or "{%" in expression:
        raise TemplateProblemError("Una condición es una expresión: escríbela sin {{ }}.")
    found: set[str] = set()
    _walk(_parse("{{ (" + expression + ") }}"), found)
    return frozenset(found)


def value_references(value: Any) -> frozenset[str]:
    """Recorre un JSON de configuración y junta las citas de todos sus textos."""
    found: set[str] = set()
    if isinstance(value, str):
        found |= template_references(value)
    elif isinstance(value, dict):
        for item in value.values():
            found |= value_references(item)
    elif isinstance(value, list):
        for item in value:
            found |= value_references(item)
    return frozenset(found)
