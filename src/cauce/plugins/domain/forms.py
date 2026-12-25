"""Formulario generado desde el JSON Schema de la configuración (PLAN.md §6 y §9).

Cada propiedad del esquema se vuelve un campo:

| Esquema | Campo |
|---|---|
| `string` | texto (o área de texto con `widget: textarea`) |
| `string` con `enum` | lista de opciones |
| `integer` / `number` | número |
| `boolean` | casilla |
| `object` | filas «dato = valor» (ver `rows`) |
| `array` de textos | una línea por elemento |
| cualquier otro | JSON en área de texto |

Las filas y las líneas también aceptan JSON en el campo de siempre.

Los textos admiten plantillas; los números y las opciones, no.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from cauce.plugins.domain.rows import Row, RowsError, from_rows, to_rows

PREFIX = "cfg-"
KINDS = ("text", "textarea", "choice", "integer", "number", "boolean", "rows", "lines", "json")


@dataclass(frozen=True, slots=True)
class FormField:
    name: str
    label: str
    kind: str
    required: bool
    help: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    default: Any = None
    minimum: float | None = None
    maximum: float | None = None
    max_length: int | None = None
    # Tiene valor por defecto, pero en pantalla hay que escribirlo.
    expected: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def input_name(self) -> str:
        return PREFIX + self.name

    @property
    def names_input(self) -> str:
        return self.input_name + "-dato"

    @property
    def values_input(self) -> str:
        return self.input_name + "-valor"


def _resolve(schema: Mapping[str, Any], prop: Mapping[str, Any]) -> Mapping[str, Any]:
    """Quita `$ref` y `anyOf` con null (campo opcional)."""
    if "$ref" in prop:
        name = prop["$ref"].rsplit("/", 1)[-1]
        return {
            **schema.get("$defs", {}).get(name, {}),
            **{k: v for k, v in prop.items() if k != "$ref"},
        }
    options = [p for p in prop.get("anyOf", []) if p.get("type") != "null"]
    if len(options) == 1:
        return {**options[0], **{k: v for k, v in prop.items() if k != "anyOf"}}
    return prop


def _kind(prop: Mapping[str, Any]) -> str:
    if prop.get("widget") == "template":
        return "text"  # un valor cualquiera escrito como plantilla: {{ … }}
    kind = prop.get("type")
    if "enum" in prop and kind in {"string", None}:
        return "choice"
    if kind == "string":
        return "textarea" if prop.get("widget") == "textarea" else "text"
    if kind in {"integer", "number", "boolean"}:
        return str(kind)
    if kind == "object":
        return "rows"
    if kind == "array" and prop.get("items", {}).get("type") == "string":
        return "lines"
    return "json"


def _all_strings(prop: Mapping[str, Any]) -> bool:
    values = prop.get("additionalProperties")
    return isinstance(values, Mapping) and values.get("type") == "string"


def form_fields(model: type[BaseModel]) -> list[FormField]:
    schema = model.model_json_schema()
    required = set(schema.get("required", []))
    fields = []
    for name, raw in schema.get("properties", {}).items():
        prop = _resolve(schema, raw)
        kind = _kind(prop)
        fields.append(
            FormField(
                name=name,
                label=prop.get("title", name),
                kind=kind,
                required=name in required or bool(prop.get("expected")),
                expected=bool(prop.get("expected")),
                help=prop.get("description", ""),
                choices=tuple((str(v), str(v) or "Ninguno") for v in prop.get("enum", ())),
                default=prop.get("default"),
                minimum=prop.get("minimum"),
                maximum=prop.get("maximum"),
                max_length=prop.get("maxLength"),
                extra={
                    "nested": bool(prop.get("nested")),
                    "strings": _all_strings(prop),
                }
                if kind == "rows"
                else {},
            )
        )
    return fields


def display_value(spec: FormField, value: Any) -> str:
    """Valor para mostrar en el campo."""
    if value is None:
        return ""
    if spec.kind in {"json", "rows"}:
        return json.dumps(value, indent=2, ensure_ascii=False)
    if spec.kind == "lines":
        return "\n".join(str(item) for item in value)
    if spec.kind == "boolean":
        return "1" if value else ""
    return str(value)


def initial_values(fields: list[FormField], config: Mapping[str, Any]) -> dict[str, str]:
    return {f.name: display_value(f, config.get(f.name, f.default)) for f in fields}


def _many(data: Mapping[str, Any], name: str) -> list[str]:
    getlist = getattr(data, "getlist", None)
    return list(getlist(name)) if getlist else list(data.get(name, ()))


def posted_rows(spec: FormField, data: Mapping[str, Any]) -> list[Row] | None:
    """Las filas que se escribieron, o `None` si el formulario no las trae."""
    names = _many(data, spec.names_input)
    return list(zip(names, _many(data, spec.values_input), strict=False)) if names else None


def rows_for(spec: FormField, value: Any) -> list[Row]:
    return to_rows(value, **spec.extra)


def _json(text: str) -> Any:
    try:
        return json.loads(text) if text else None
    except json.JSONDecodeError as bad:
        raise ValueError(f"JSON inválido (línea {bad.lineno}, columna {bad.colno}).") from bad


def _lines(text: str) -> Any:
    if text.startswith("["):
        return _json(text)
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_form(
    fields: list[FormField], data: Mapping[str, str]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Del formulario a la configuración. Un campo vacío y opcional se omite (usa su valor
    por defecto); el resto de la validación la hace el modelo Pydantic."""
    config: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for spec in fields:
        raw = data.get(spec.input_name, "")
        if spec.kind == "boolean":
            config[spec.name] = raw in {"1", "on", "true"}
            continue
        if spec.kind == "rows" and (rows := posted_rows(spec, data)) is not None:
            try:
                found = from_rows(rows, **spec.extra)
            except RowsError as bad:
                errors[spec.name] = str(bad)
            else:
                if found or spec.required:
                    config[spec.name] = found
            continue
        text = raw if spec.kind in {"text", "textarea"} else raw.strip()
        if text == "" and spec.expected:
            errors[spec.name] = "Escribe este dato."
            continue
        if text == "" and not spec.required:
            continue
        if spec.kind in {"integer", "number"}:
            try:
                config[spec.name] = int(text) if spec.kind == "integer" else float(text)
            except ValueError:
                errors[spec.name] = "Escribe un número."
        elif spec.kind in {"json", "rows", "lines"}:
            try:
                config[spec.name] = _lines(text) if spec.kind == "lines" else _json(text)
            except ValueError as bad:
                errors[spec.name] = str(bad)
        else:
            config[spec.name] = text
    return config, errors
