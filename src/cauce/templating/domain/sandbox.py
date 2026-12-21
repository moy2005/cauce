"""Plantillas en un sandbox con límites (PLAN.md §6 y §8, ADR 0006).

- `ImmutableSandboxedEnvironment`: sin atributos privados (`__class__`, `__globals__`…) ni
  métodos que cambian datos (`list.append`, `dict.update`…).
- `StrictUndefined`: citar algo que no existe es un error, no un texto vacío.
- Sin funciones globales (`range`, `lipsum`, `cycler`, `joiner`, `namespace`) y con filtros
  en lista blanca.
- Límites: plantilla ≤ 8 KB, resultado ≤ 256 KB y 100 ms por campo. El tiempo se vigila
  con un rastreador de líneas activo solo en el código de la plantilla, así un bucle vacío
  tampoco se escapa. `*` y `**` se revisan antes de calcularse.

Un texto que es solo `{{ expresión }}` devuelve el valor tal cual (número, lista, objeto);
cualquier otro devuelve texto.
"""

import operator
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from functools import lru_cache
from types import FrameType
from typing import Any

from jinja2 import (
    StrictUndefined,
    Template,
    TemplateError,
    TemplateSyntaxError,
    UndefinedError,
)
from jinja2.exceptions import SecurityError
from jinja2.sandbox import ImmutableSandboxedEnvironment

from cauce.templating.domain.references import MAX_TEMPLATE_LENGTH, TemplateProblemError

MAX_RESULT_LENGTH = 256 * 1024
TIME_LIMIT_S = 0.1
MAX_POWER = 1000
# Nombre que Jinja da al código compilado desde texto; el rastreador de tiempo lo busca.
TEMPLATE_FILE = "<template>"
ALLOWED_FILTERS = frozenset(
    {
        "abs",
        "capitalize",
        "default",
        "d",
        "first",
        "float",
        "int",
        "join",
        "last",
        "length",
        "count",
        "lower",
        "max",
        "min",
        "replace",
        "round",
        "sort",
        "string",
        "sum",
        "title",
        "tojson",
        "trim",
        "truncate",
        "unique",
        "upper",
        "urlencode",
        "wordcount",
        "list",
        "map",
        "select",
        "reject",
        "selectattr",
        "rejectattr",
        "items",
        "dictsort",
    }
)
_ONLY_EXPRESSION = re.compile(r"^\s*\{\{(?P<expr>(?:(?!\}\}|\{\{|\{%|\{#).)*)\}\}\s*$", re.DOTALL)


class TemplateRenderError(TemplateProblemError):
    """La plantilla falló al evaluarse: dato inexistente, operación prohibida o límite."""


class _Sandbox(ImmutableSandboxedEnvironment):
    intercepted_binops = frozenset({"*", "**"})

    def call_binop(
        self,
        context: Any,  # noqa: ARG002 - firma que define Jinja
        operator_name: str,
        left: Any,
        right: Any,
    ) -> Any:
        if operator_name == "**":
            if isinstance(right, int | float) and abs(right) > MAX_POWER:
                raise TemplateRenderError(f"Potencia demasiado grande (máximo {MAX_POWER}).")
            return operator.pow(left, right)
        # `*`: repetir texto o listas puede crear valores enormes.
        size = None
        if isinstance(left, str | list | tuple) and isinstance(right, int):
            size = len(left) * right
        elif isinstance(right, str | list | tuple) and isinstance(left, int):
            size = len(right) * left
        if size is not None and size > MAX_RESULT_LENGTH:
            raise TemplateRenderError("El resultado pasa de 256 KB.")
        return operator.mul(left, right)


def _environment() -> _Sandbox:
    env = _Sandbox(undefined=StrictUndefined, autoescape=False)
    env.globals.clear()
    env.filters = {name: f for name, f in env.filters.items() if name in ALLOWED_FILTERS}
    return env


_ENV = _environment()


@contextmanager
def _deadline(seconds: float) -> Iterator[None]:
    """Corta la plantilla si tarda más de `seconds`, aunque no produzca salida."""
    limit = time.perf_counter() + seconds

    def local(_frame: FrameType, _event: str, _arg: Any) -> Callable[..., Any] | None:
        if time.perf_counter() > limit:
            raise TemplateRenderError(f"La plantilla tardó más de {int(seconds * 1000)} ms.")
        return local

    def global_(frame: FrameType, _event: str, _arg: Any) -> Callable[..., Any] | None:
        return local if frame.f_code.co_filename == TEMPLATE_FILE else None

    # Mientras corre la plantilla se pausa el rastreador que hubiera (cobertura, depurador):
    # encadenarlo no sirve, porque el de cobertura se reinstala y quitaría este límite.
    previous = sys.gettrace()
    sys.settrace(global_)
    try:
        yield
    finally:
        sys.settrace(previous)


def _check_source(source: str) -> None:
    if len(source) > MAX_TEMPLATE_LENGTH:
        raise TemplateRenderError(f"La plantilla pasa de {MAX_TEMPLATE_LENGTH // 1024} KB.")


def _size(value: Any) -> int:
    return len(value) if isinstance(value, str) else len(repr(value))


def _translate(error: Exception) -> TemplateRenderError:
    if isinstance(error, TemplateRenderError):
        return error
    if isinstance(error, UndefinedError):
        return TemplateRenderError(f"Dato inexistente: {error.message}")
    if isinstance(error, SecurityError):
        return TemplateRenderError("Operación no permitida en una plantilla.")
    if isinstance(error, TemplateSyntaxError):
        return TemplateRenderError(f"Plantilla inválida (línea {error.lineno}): {error.message}")
    if isinstance(error, TemplateError):
        return TemplateRenderError(f"Error en la plantilla: {error.message}")
    return TemplateRenderError(f"Error al evaluar la plantilla: {type(error).__name__}.")


@lru_cache(maxsize=512)
def _expression(source: str) -> Any:
    return _ENV.compile_expression(source, undefined_to_none=False)


@lru_cache(maxsize=512)
def _template(source: str) -> Template:
    return _ENV.from_string(source)


def render(source: str, context: Mapping[str, Any]) -> Any:
    """Evalúa un texto. `{{ x }}` solo devuelve el valor de `x`; lo demás, texto."""
    if "{{" not in source and "{%" not in source:
        return source
    _check_source(source)
    try:
        match = _ONLY_EXPRESSION.match(source)
        if match:
            code = _expression(match.group("expr"))
            with _deadline(TIME_LIMIT_S):
                value = code(**context)
            if isinstance(value, StrictUndefined):
                str(value)  # lanza UndefinedError con el nombre que falta
        else:
            template = _template(source)
            parts: list[str] = []
            length = 0
            with _deadline(TIME_LIMIT_S):
                for chunk in template.generate(**context):
                    length += len(chunk)
                    if length > MAX_RESULT_LENGTH:
                        raise TemplateRenderError("El resultado pasa de 256 KB.")
                    parts.append(chunk)
            value = "".join(parts)
    except (TemplateError, TemplateRenderError, ArithmeticError, TypeError, ValueError) as error:
        raise _translate(error) from error
    except RecursionError as error:
        raise TemplateRenderError("La plantilla es demasiado profunda.") from error
    if _size(value) > MAX_RESULT_LENGTH:
        raise TemplateRenderError("El resultado pasa de 256 KB.")
    return value


def evaluate(expression: str, context: Mapping[str, Any]) -> Any:
    """Condición de arista: una expresión sin llaves."""
    return render("{{ " + expression + " }}", context) if expression.strip() else True


def render_value(value: Any, context: Mapping[str, Any]) -> Any:
    """Recorre un JSON y evalúa cada texto. Las claves no se evalúan."""
    if isinstance(value, str):
        return render(value, context)
    if isinstance(value, dict):
        return {key: render_value(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [render_value(item, context) for item in value]
    return value
