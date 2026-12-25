"""Geometría del grafo para la plantilla `workflows/_graph_svg.html` (PLAN.md §9).

El layout (capas por camino más largo y baricentro) sale de `graphs`; aquí se convierte en
cajas, curvas de Bézier y etiquetas. El SVG se arma en el servidor: sin JavaScript.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from cauce.graphs.api import GAP_X, GAP_Y, MARGIN, NODE_HEIGHT, NODE_WIDTH, Problem, layout
from cauce.plugins.api import PLUGINS, TRIGGER
from cauce.shared.api import step_name
from cauce.workflows.domain.definition import Definition, EdgeSpec

MAX_KEY_CHARS = 20
MAX_KEY_CHARS_WITH_ICON = 17  # el ícono ocupa la esquina
_H = NODE_HEIGHT // 2
GAP_LAYERS = 66  # entre renglones, con el diagrama de arriba abajo
GAP_COLUMNS = 40
LABEL_GAP = 42  # la etiqueta va a la derecha del «+»
ADD_GAP = 34  # del borde de un paso final a su botón «+»
ICONS = {
    TRIGGER: "bolt",
    "http_request": "globe",
    "transform": "edit",
    "condition": "flow",
    "filter": "skip",
    "set_variables": "log",
    "wait": "clock",
    "send_email": "mail",
    "slack_message": "chat",
    "discord_message": "chat",
    "telegram_message": "chat",
    "github_issue": "external",
    "datastore_insert": "table",
    "datastore_query": "search",
}
# Arma la dirección del botón «+»: (después de, antes de, tipo de conexión)
AddHref = Callable[[str, str, str], str]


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
class AddShape:
    """Un botón «+»: en medio de una conexión o después de un paso final."""

    x: int
    y: int
    href: str
    label: str
    line: str = ""


@dataclass(frozen=True, slots=True)
class GraphView:
    nodes: list[NodeShape]
    edges: list[EdgeShape]
    width: int
    height: int
    description: str
    link_label: str
    adds: tuple[AddShape, ...] = ()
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


def _condition_label(edge: EdgeSpec) -> str:
    """Las condiciones que arma el editor se leen «sí» y «no»."""
    answer = f"nodes.{edge.source}.output.result"
    return {answer: "sí", f"not {answer}": "no"}.get(edge.condition, "condición")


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


@dataclass(frozen=True, slots=True)
class _Placed:
    """Dónde va cada caja y por dónde entran y salen las conexiones."""

    corners: dict[str, tuple[int, int]]
    width: int
    height: int
    vertical: bool

    def exit(self, key: str) -> tuple[int, int]:
        x, y = self.corners[key]
        return (x + NODE_WIDTH // 2, y + NODE_HEIGHT) if self.vertical else (x + NODE_WIDTH, y + _H)

    def entry(self, key: str) -> tuple[int, int]:
        x, y = self.corners[key]
        return (x + NODE_WIDTH // 2, y - 2) if self.vertical else (x - 2, y + _H)

    def curve(self, start: tuple[int, int], end: tuple[int, int]) -> str:
        (x1, y1), (x2, y2) = start, end
        if self.vertical:
            middle = (y1 + y2) // 2
            return f"M{x1} {y1} C {x1} {middle}, {x2} {middle}, {x2} {y2}"
        middle = (x1 + x2) // 2
        return f"M{x1} {y1} C {middle} {y1}, {middle} {y2}, {x2} {y2}"


def _place(definition: Definition, *, vertical: bool, room: int) -> _Placed:
    """De izquierda a derecha, o de arriba abajo: las capas pasan a ser renglones."""
    placed = layout(definition.keys, definition.graph_edges())
    if not vertical:
        corners = {key: (box.x, box.y) for key, box in placed.boxes.items()}
        return _Placed(corners, placed.width + room, placed.height, vertical)
    corners = {}
    for key, box in placed.boxes.items():
        layer = (box.x - MARGIN) // (NODE_WIDTH + GAP_X)
        row = (box.y - MARGIN) / (NODE_HEIGHT + GAP_Y)
        corners[key] = (
            MARGIN + round(row * (NODE_WIDTH + GAP_COLUMNS)),
            MARGIN + layer * (NODE_HEIGHT + GAP_LAYERS),
        )
    right = max((x for x, _ in corners.values()), default=0) + NODE_WIDTH + MARGIN
    bottom = max((y for _, y in corners.values()), default=0) + NODE_HEIGHT + MARGIN + room
    return _Placed(corners, right, bottom, vertical)


def build(
    definition: Definition,
    *,
    problems: Iterable[Problem] = (),
    href: Callable[[str], str] | None = None,
    link_label: str = "Editar el paso",
    states: Mapping[str, NodeState] | None = None,
    edges_taken: Mapping[tuple[str, str, str], bool] | None = None,
    selected: str = "",
    add: AddHref | None = None,
    vertical: bool = False,
) -> GraphView:
    """El grafo de una definición; con `states` y `edges_taken`, el de una ejecución."""
    states = states or {}
    flagged = {key for problem in problems for key in problem.nodes}
    keys = definition.keys
    placed = _place(definition, vertical=vertical, room=ADD_GAP if add else 0)
    nodes = []
    for spec in definition.nodes:
        x, y = placed.corners[spec.key]
        plugin = PLUGINS.get(spec.plugin)
        bad = spec.key in flagged
        state = states.get(spec.key)
        tone = "fail" if bad else ""
        icon = "alert" if bad else ICONS.get(spec.plugin, "")
        icon = state.icon if state else icon
        nodes.append(
            NodeShape(
                key=spec.key,
                short_key=_short(spec.key, MAX_KEY_CHARS_WITH_ICON if icon else MAX_KEY_CHARS),
                plugin=plugin.label if plugin else spec.plugin,
                x=x,
                y=y,
                tone=state.tone if state else tone,
                icon=icon,
                href=href(spec.key) if href else None,
                state=state.text if state else "",
                selected=spec.key == selected,
            )
        )
    edges = []
    adds: list[AddShape] = []
    for edge in definition.edges:
        (x1, y1), (x2, y2) = start, end = placed.exit(edge.source), placed.entry(edge.target)
        middle, center = (x1 + x2) // 2, (y1 + y2) // 2
        # Etiquetas cortas para que quepan entre capas; la condición completa va en <title>
        # y en la lista de conexiones.
        label = "si falla" if edge.kind == "error" else ""
        if edge.condition:
            label = _condition_label(edge) if not label else "si falla y…"
        mode = "taken"
        if edges_taken is not None:
            known = edges_taken.get(edge.identity)
            mode = "" if known is None else ("taken" if known else "skipped")
        edges.append(
            EdgeShape(
                path=placed.curve(start, end),
                kind=edge.kind,
                label=label,
                label_x=middle + ((LABEL_GAP if add else LABEL_GAP // 2) if vertical else 0),
                label_y=center + (-18 if add and not vertical else 4),
                title=f"{edge.source} → {edge.target}"
                + (" (si falla)" if edge.kind == "error" else "")
                + (f": {edge.condition}" if edge.condition else ""),
                mode=mode,
            )
        )
        if add:
            adds.append(
                AddShape(
                    middle,
                    center,
                    add(edge.source, edge.target, edge.kind),
                    f"Agregar un paso entre {step_name(edge.source)} y {step_name(edge.target)}",
                )
            )
    if add:
        sources = {edge.source for edge in definition.edges}
        for key in (k for k in keys if k not in sources):
            x, y = placed.exit(key)
            line = f"M{x} {y} V{y + ADD_GAP - 12}" if vertical else f"M{x} {y} H{x + ADD_GAP - 12}"
            if vertical:
                y += ADD_GAP
            else:
                x += ADD_GAP
            label = f"Agregar un paso después de {step_name(key)}"
            adds.append(AddShape(x, y, add(key, "", ""), label, line))
    description = _describe(definition, flagged, states)
    return GraphView(
        nodes, edges, placed.width, placed.height, description, link_label, tuple(adds)
    )
