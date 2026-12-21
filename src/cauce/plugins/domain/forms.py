"""Formulario generado desde el JSON Schema de la configuración (PLAN.md §6 y §9).

Cada propiedad del esquema se vuelve un campo:

| Esquema | Campo |
|---|---|
| `string` | texto (o área de texto con `widget: textarea`) |
| `string` con `enum` | lista de opciones |
| `integer` / `number` | número |
| `boolean` | casilla |
| `object`, `array` o cualquier valor | JSON en área de texto |

Los textos admiten plantillas; los números y las opciones, no.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

PREFIX = "cfg-"
KINDS = ("text", "textarea", "choice", "integer", "number", "boolean", "json")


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
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def input_name(self) -> str:
        return PREFIX + self.name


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
    return "json"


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
                required=name in required,
                help=prop.get("description", ""),
                choices=tuple((str(v), str(v) or "Ninguno") for v in prop.get("enum", ())),
                default=prop.get("default"),
                minimum=prop.get("minimum"),
                maximum=prop.get("maximum"),
                max_length=prop.get("maxLength"),
            )
        )
    return fields


def display_value(spec: FormField, value: Any) -> str:
    """Valor para mostrar en el campo."""
    if value is None:
        return ""
    if spec.kind == "json":
        return json.dumps(value, indent=2, ensure_ascii=False)
    if spec.kind == "boolean":
        return "1" if value else ""
    return str(value)


def initial_values(fields: list[FormField], config: Mapping[str, Any]) -> dict[str, str]:
    return {f.name: display_value(f, config.get(f.name, f.default)) for f in fields}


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
        text = raw if spec.kind in {"text", "textarea"} else raw.strip()
        if text == "" and not spec.required:
            continue
        if spec.kind in {"integer", "number"}:
            try:
                config[spec.name] = int(text) if spec.kind == "integer" else float(text)
            except ValueError:
                errors[spec.name] = "Escribe un número."
        elif spec.kind == "json":
            try:
                config[spec.name] = json.loads(text) if text else None
            except json.JSONDecodeError as bad:
                errors[spec.name] = f"JSON inválido (línea {bad.lineno}, columna {bad.colno})."
        else:
            config[spec.name] = text
    return config, errors
