"""Geometría del grafo para la plantilla `workflows/_graph.html` (PLAN.md §9).

El layout (capas por camino más largo y baricentro) sale de `graphs`; aquí se convierte en
cajas, curvas de Bézier y etiquetas. El SVG se arma en el servidor: sin JavaScript.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from cauce.graphs.api import NODE_HEIGHT, NODE_WIDTH, Problem, layout
from cauce.plugins.api import PLUGINS, TRIGGER
from cauce.workflows.domain.definition import Definition

MAX_KEY_CHARS = 20
MAX_KEY_CHARS_WITH_ICON = 17  # el ícono de estado ocupa la esquina


@dataclass(frozen=True, slots=True)
class NodeState:
    """Cómo va un paso en una ejecución. El color nunca va solo: lleva ícono y texto."""

    tone: str
    icon: str
    text: str


@dataclass(frozen=True, slots=True)
class NodeShape:
    key: str
    short_key: str
    plugin: str
    x: int
    y: int
    tone: str
    icon: str
    href: str | None
    state: str = ""
    selected: bool = False


@dataclass(frozen=True, slots=True)
class EdgeShape:
    path: str
    kind: str
    label: str
    label_x: int
    label_y: int
    title: str
    # «taken», «skipped» o vacío si aún no se sabe. En el editor todas se ven normales.
    mode: str = "taken"


@dataclass(frozen=True, slots=True)
class GraphView:
    nodes: list[NodeShape]
    edges: list[EdgeShape]
    width: int
    height: int
    description: str
    link_label: str
    node_width: int = NODE_WIDTH
    node_height: int = NODE_HEIGHT

    @property
    def ring_width(self) -> int:
        return self.node_width + 8

    @property
    def ring_height(self) -> int:
        return self.node_height + 8


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _describe(definition: Definition, flagged: set[str], states: Mapping[str, NodeState]) -> str:
    notes = dict.fromkeys(flagged, "con problemas")
    notes |= {key: state.text for key, state in states.items()}
    steps = ", ".join(
        f"{node.key}{f' ({notes[node.key]})' if node.key in notes else ''}"
        for node in definition.nodes
    )
    links = "; ".join(
        f"{e.source} → {e.target}{' si falla' if e.kind == 'error' else ''}"
        for e in definition.edges
    )
    return f"Pasos: {steps or 'ninguno'}. Conexiones: {links or 'ninguna'}."


def build(
    definition: Definition,
    *,
    problems: Iterable[Problem] = (),
    href: Callable[[str], str] | None = None,
    link_label: str = "Editar el paso",
    states: Mapping[str, NodeState] | None = None,
    edges_taken: Mapping[tuple[str, str, str], bool] | None = None,
    selected: str = "",
) -> GraphView:
    """El grafo de una definición; con `states` y `edges_taken`, el de una ejecución."""
    states = states or {}
    flagged = {key for problem in problems for key in problem.nodes}
    keys = definition.keys
    placed = layout(keys, definition.graph_edges())
    nodes = []
    for spec in definition.nodes:
        box = placed.boxes[spec.key]
        plugin = PLUGINS.get(spec.plugin)
        bad = spec.key in flagged
        state = states.get(spec.key)
        tone = "fail" if bad else ""
        icon = "alert" if bad else ("bolt" if spec.plugin == TRIGGER else "")
        icon = state.icon if state else icon
        nodes.append(
            NodeShape(
                key=spec.key,
                short_key=_short(spec.key, MAX_KEY_CHARS_WITH_ICON if icon else MAX_KEY_CHARS),
                plugin=plugin.label if plugin else spec.plugin,
                x=box.x,
                y=box.y,
                tone=state.tone if state else tone,
                icon=icon,
                href=href(spec.key) if href else None,
                state=state.text if state else "",
                selected=spec.key == selected,
            )
        )
    edges = []
    for edge in definition.edges:
        source, target = placed.boxes[edge.source], placed.boxes[edge.target]
        x1, y1 = source.x + NODE_WIDTH, source.y + NODE_HEIGHT // 2
        x2, y2 = target.x - 2, target.y + NODE_HEIGHT // 2
        middle = (x1 + x2) // 2
        # Etiquetas cortas para que quepan entre capas; la condición completa va en <title>
        # y en la lista de conexiones.
        label = "si falla" if edge.kind == "error" else ""
        if edge.condition:
            label = "condición" if not label else "si falla y…"
        mode = "taken"
        if edges_taken is not None:
            known = edges_taken.get(edge.identity)
            mode = "" if known is None else ("taken" if known else "skipped")
        edges.append(
            EdgeShape(
                path=f"M{x1} {y1} C {middle} {y1}, {middle} {y2}, {x2} {y2}",
                kind=edge.kind,
                label=label,
                label_x=middle,
                label_y=(y1 + y2) // 2 + 4,
                title=f"{edge.source} → {edge.target}"
                + (" (si falla)" if edge.kind == "error" else "")
                + (f": {edge.condition}" if edge.condition else ""),
                mode=mode,
            )
        )
    description = _describe(definition, flagged, states)
    return GraphView(nodes, edges, placed.width, placed.height, description, link_label)
