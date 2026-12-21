"""Posiciones del grafo para dibujarlo (PLAN.md §9).

1. Capas por camino más largo desde las fuentes (a partir del orden de Kahn).
2. Orden dentro de cada capa con la heurística del baricentro, para reducir cruces.
3. Cada capa se centra en vertical. De izquierda a derecha.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from cauce.graphs.domain.dag import Edge, topological_order

NODE_WIDTH = 180
NODE_HEIGHT = 56
GAP_X = 100
GAP_Y = 34
MARGIN = 20
SWEEPS = 4


@dataclass(frozen=True, slots=True)
class Box:
    key: str
    x: int
    y: int
    layer: int
    row: int


@dataclass(frozen=True, slots=True)
class Layout:
    boxes: dict[str, Box]
    width: int
    height: int


def layers(nodes: Sequence[str], edges: Sequence[Edge]) -> dict[str, int]:
    order = topological_order(nodes, edges)
    if order is None:
        raise ValueError("No se puede dibujar un grafo con ciclos.")
    layer = dict.fromkeys(nodes, 0)
    for node in order:
        for edge in edges:
            if edge.source == node and edge.target in layer:
                layer[edge.target] = max(layer[edge.target], layer[node] + 1)
    return layer


def _barycenter(
    ordering: list[list[str]], neighbours: dict[str, list[str]], position: dict[str, float]
) -> None:
    for column in ordering:
        weights = {}
        for index, node in enumerate(column):
            linked = [position[n] for n in neighbours[node] if n in position]
            weights[node] = sum(linked) / len(linked) if linked else float(index)
        column.sort(key=lambda node: weights[node])
        for index, node in enumerate(column):
            position[node] = float(index)


def layout(nodes: Sequence[str], edges: Sequence[Edge]) -> Layout:
    if not nodes:
        return Layout({}, MARGIN * 2, MARGIN * 2)
    layer_of = layers(nodes, edges)
    count = max(layer_of.values()) + 1
    ordering: list[list[str]] = [[] for _ in range(count)]
    for node in nodes:
        ordering[layer_of[node]].append(node)
    preds: dict[str, list[str]] = defaultdict(list)
    succs: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        preds[edge.target].append(edge.source)
        succs[edge.source].append(edge.target)
    position = {node: float(i) for column in ordering for i, node in enumerate(column)}
    for _ in range(SWEEPS):
        _barycenter(ordering[1:], preds, position)
        _barycenter(list(reversed(ordering[:-1])), succs, position)

    rows = max(len(column) for column in ordering)
    step_y = NODE_HEIGHT + GAP_Y
    boxes = {}
    for layer, column in enumerate(ordering):
        offset = (rows - len(column)) * step_y / 2
        for row, node in enumerate(column):
            boxes[node] = Box(
                node,
                MARGIN + layer * (NODE_WIDTH + GAP_X),
                round(MARGIN + offset + row * step_y),
                layer,
                row,
            )
    width = MARGIN * 2 + count * NODE_WIDTH + (count - 1) * GAP_X
    height = MARGIN * 2 + rows * NODE_HEIGHT + (rows - 1) * GAP_Y
    return Layout(boxes, width, height)
