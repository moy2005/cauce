"""Definición de un flujo (nodos y aristas) y su validación.

Dos niveles:
- **Borrador:** cada paso bien formado y sin ciclos. Se comprueba en cada cambio.
- **Publicación:** además, un solo inicio, todo alcanzable y plantillas que solo citan pasos
  anteriores. Así una versión publicada siempre se puede ejecutar.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal
from uuid import UUID

from cauce.graphs.api import (
    Edge,
    Problem,
    ancestors,
    check_references,
    check_structure,
    cycle_problem,
    find_cycle,
)
from cauce.plugins.api import TRIGGER, PluginInfo
from cauce.shared.api import step_name
from cauce.templating.api import TemplateProblemError, expression_references, value_references

KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_NODES = 100
MAX_EDGES = 300
MAX_CONFIG_BYTES = 16 * 1024
MAX_CONDITION_LENGTH = 1000
MAX_RETRIES = 10
MAX_TIMEOUT_S = 900
OnError = Literal["stop", "continue"]
EdgeKind = Literal["success", "error"]
ON_ERROR = ("stop", "continue")
EDGE_KINDS = ("success", "error")


@dataclass(frozen=True, slots=True)
class NodeSpec:
    key: str
    plugin: str
    config: Mapping[str, Any] = field(default_factory=dict)
    credential_id: UUID | None = None
    on_error: str = "stop"
    retry_max: int = 3
    timeout_s: int = 30


@dataclass(frozen=True, slots=True)
class EdgeSpec:
    source: str
    target: str
    kind: str = "success"
    condition: str = ""

    @property
    def identity(self) -> tuple[str, str, str]:
        return (self.source, self.target, self.kind)


@dataclass(frozen=True, slots=True)
class Definition:
    nodes: tuple[NodeSpec, ...] = ()
    edges: tuple[EdgeSpec, ...] = ()

    @property
    def keys(self) -> list[str]:
        return [node.key for node in self.nodes]

    def node(self, key: str) -> NodeSpec | None:
        return next((node for node in self.nodes if node.key == key), None)

    def graph_edges(self) -> list[Edge]:
        return [Edge(edge.source, edge.target, edge.kind) for edge in self.edges]


def starter() -> Definition:
    """Todo flujo nace con su inicio."""
    return Definition(nodes=(NodeSpec("inicio", TRIGGER, retry_max=0),))


# Cambios (puros): devuelven una definición nueva.


def put_node(definition: Definition, node: NodeSpec, *, replacing: str | None = None) -> Definition:
    """Agrega un paso o reemplaza `replacing`. Si cambia la clave, sus conexiones la siguen."""
    if replacing is None:
        return replace(definition, nodes=(*definition.nodes, node))
    nodes = tuple(node if n.key == replacing else n for n in definition.nodes)
    edges = tuple(
        replace(
            edge,
            source=node.key if edge.source == replacing else edge.source,
            target=node.key if edge.target == replacing else edge.target,
        )
        for edge in definition.edges
    )
    return Definition(nodes, edges)


def remove_node(definition: Definition, key: str) -> Definition:
    """Quita un paso. Si estaba entre dos, los une: el flujo no se queda cortado."""
    left = Definition(
        tuple(n for n in definition.nodes if n.key != key),
        tuple(e for e in definition.edges if key not in (e.source, e.target)),
    )
    before = [e for e in definition.edges if e.target == key and e.source != key]
    after = [e for e in definition.edges if e.source == key and e.target != key]
    if len(before) == len(after) == 1 and after[0].kind == "success" and not after[0].condition:
        bridge = replace(before[0], target=after[0].target)
        if bridge.identity not in {e.identity for e in left.edges}:
            return put_edge(left, bridge)
    return left


def insert_node(
    definition: Definition, node: NodeSpec, identity: tuple[str, str, str]
) -> Definition:
    """Agrega un paso en medio de una conexión. Si ya no existe, queda después de su origen."""
    added = put_node(definition, node)
    source, target, kind = identity
    found = next((e for e in definition.edges if e.identity == identity), None)
    if found is None:
        return put_edge(added, EdgeSpec(source, node.key))
    first = EdgeSpec(source, node.key, kind, found.condition)
    return put_edge(put_edge(remove_edge(added, identity), first), EdgeSpec(node.key, target))


def put_edge(definition: Definition, edge: EdgeSpec) -> Definition:
    kept = tuple(e for e in definition.edges if e.identity != edge.identity)
    return replace(definition, edges=(*kept, edge))


def remove_edge(definition: Definition, identity: tuple[str, str, str]) -> Definition:
    return replace(definition, edges=tuple(e for e in definition.edges if e.identity != identity))


# Validación


def _node_problems(node: NodeSpec, plugins: Mapping[str, PluginInfo]) -> list[Problem]:
    culprit = (node.key,)
    problems = []
    if not KEY.fullmatch(node.key):
        problems.append(
            Problem(
                "invalid_key",
                "Escribe un nombre con letras o números, de hasta 40 caracteres.",
                culprit,
            )
        )
    plugin = plugins.get(node.plugin)
    if plugin is None:
        problems.append(
            Problem("unknown_plugin", f"«{node.key}» usa un tipo de paso que no existe.", culprit)
        )
    elif plugin.needs_credential and node.credential_id is None:
        problems.append(
            Problem("missing_credential", f"«{node.key}» necesita una cuenta conectada.", culprit)
        )
    elif not plugin.accepts_credential and node.credential_id is not None:
        problems.append(
            Problem("unexpected_credential", f"«{node.key}» no usa cuentas conectadas.", culprit)
        )
    if node.on_error not in ON_ERROR:
        problems.append(
            Problem("invalid_on_error", f"«{node.key}»: «si falla» no es válido.", culprit)
        )
    if not 0 <= node.retry_max <= MAX_RETRIES:
        problems.append(
            Problem(
                "invalid_retries",
                f"«{node.key}»: los reintentos van de 0 a {MAX_RETRIES}.",
                culprit,
            )
        )
    if not 1 <= node.timeout_s <= MAX_TIMEOUT_S:
        problems.append(
            Problem(
                "invalid_timeout",
                f"«{node.key}»: el tiempo límite va de 1 a {MAX_TIMEOUT_S} s.",
                culprit,
            )
        )
    if not isinstance(node.config, Mapping):
        problems.append(
            Problem(
                "invalid_config",
                f"«{node.key}»: la configuración debe ser un objeto JSON.",
                culprit,
            )
        )
    elif len(json.dumps(node.config, ensure_ascii=False).encode()) > MAX_CONFIG_BYTES:
        problems.append(
            Problem("config_too_large", f"«{node.key}»: la configuración pasa de 16 KB.", culprit)
        )
    return problems


def _edge_problems(definition: Definition) -> list[Problem]:
    problems = []
    seen: set[tuple[str, str, str]] = set()
    for edge in definition.edges:
        pair = (edge.source, edge.target)
        if edge.source == edge.target:
            problems.append(cycle_problem([edge.source, edge.source]))
        if edge.kind not in EDGE_KINDS:
            problems.append(
                Problem("invalid_edge_kind", "Una conexión tiene un tipo inválido.", pair)
            )
        if len(edge.condition) > MAX_CONDITION_LENGTH:
            problems.append(
                Problem("condition_too_long", "Una condición pasa de 1000 caracteres.", pair)
            )
        if edge.identity in seen:
            problems.append(
                Problem(
                    "duplicate_edge",
                    f"La conexión {edge.source} → {edge.target} está repetida.",
                    pair,
                )
            )
        seen.add(edge.identity)
    return problems


def draft_problems(definition: Definition, plugins: Mapping[str, PluginInfo]) -> list[Problem]:
    """Lo que nunca se acepta, ni en borrador."""
    problems: list[Problem] = []
    if len(definition.nodes) > MAX_NODES:
        problems.append(Problem("too_many_nodes", f"Un flujo puede tener hasta {MAX_NODES} pasos."))
    if len(definition.edges) > MAX_EDGES:
        problems.append(
            Problem("too_many_edges", f"Un flujo puede tener hasta {MAX_EDGES} conexiones.")
        )
    keys = definition.keys
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        problems.append(
            Problem(
                "duplicate_key",
                "Ya hay un paso con ese nombre: "
                + ", ".join(step_name(key) for key in repeated)
                + ".",
                tuple(repeated),
            )
        )
    for node in definition.nodes:
        problems += _node_problems(node, plugins)
    problems += _edge_problems(definition)
    unknown = sorted({end for e in definition.edges for end in (e.source, e.target)} - set(keys))
    if unknown:
        problems.append(
            Problem(
                "unknown_node",
                "Una conexión usa pasos que no existen: " + ", ".join(unknown) + ".",
                tuple(unknown),
            )
        )
    elif not any(p.code == "cycle" for p in problems):
        cycle = find_cycle(keys, definition.graph_edges())
        if cycle:
            problems.append(cycle_problem(cycle))
    return problems


def publish_problems(definition: Definition, plugins: Mapping[str, PluginInfo]) -> list[Problem]:
    """Todo lo de borrador, más lo necesario para ejecutar."""
    problems = draft_problems(definition, plugins)
    if problems:
        return problems
    roots = [node.key for node in definition.nodes if node.plugin == TRIGGER]
    if len(roots) != 1:
        message = (
            "Falta el paso de inicio."
            if not roots
            else "Solo puede haber un inicio: " + ", ".join(roots) + "."
        )
        return [Problem("root_count", message, tuple(roots))]
    keys, edges = definition.keys, definition.graph_edges()
    problems = check_structure(keys, edges, roots[0])
    if problems:
        return problems
    before = ancestors(keys, edges)
    for node in definition.nodes:
        plugin = plugins[node.plugin]
        for message in plugin.config_messages(node.config):
            problems.append(Problem("invalid_config", f"«{node.key}»: {message}", (node.key,)))
        try:
            refs = value_references(dict(node.config))
        except TemplateProblemError as error:
            problems.append(Problem("template_error", f"«{node.key}»: {error}", (node.key,)))
            continue
        problems += check_references(node.key, refs, before[node.key], set(keys))
    for edge in definition.edges:
        try:
            refs = expression_references(edge.condition)
        except TemplateProblemError as error:
            problems.append(
                Problem(
                    "template_error",
                    f"Condición {edge.source} → {edge.target}: {error}",
                    (edge.source, edge.target),
                )
            )
            continue
        allowed = before[edge.source] | {edge.source}
        problems += [
            p
            for p in check_references(
                edge.target, refs, allowed, set(keys), where=f"condición desde «{edge.source}»"
            )
            if p.code != "self_reference"
        ]
    return problems


# Huella para no publicar dos versiones idénticas


def canonical(definition: Definition) -> dict[str, Any]:
    def node_dict(node: NodeSpec) -> dict[str, Any]:
        data = asdict(node)
        data["config"] = dict(node.config)
        data["credential_id"] = str(node.credential_id) if node.credential_id else None
        return data

    return {
        "nodes": sorted((node_dict(n) for n in definition.nodes), key=lambda n: n["key"]),
        "edges": sorted(
            (asdict(e) for e in definition.edges),
            key=lambda e: (e["source"], e["target"], e["kind"]),
        ),
    }


def definition_hash(definition: Definition) -> str:
    text = json.dumps(
        canonical(definition), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(text.encode()).hexdigest()
