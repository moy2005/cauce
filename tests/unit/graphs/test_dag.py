"""Algoritmos de grafos: ejemplos y propiedades (PLAN.md §10)."""

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cauce.graphs.api import (
    NODE_HEIGHT,
    NODE_WIDTH,
    Edge,
    ancestors,
    check_references,
    check_structure,
    find_cycle,
    layout,
    reachable,
    topological_order,
)


@st.composite
def dags(draw: st.DrawFn, min_nodes: int = 1, max_nodes: int = 25) -> tuple[list[str], list[Edge]]:
    """DAG al azar: se sortea un orden oculto y solo hay aristas «hacia adelante» en él."""
    count = draw(st.integers(min_nodes, max_nodes))
    hidden = draw(st.permutations([f"n{i}" for i in range(count)]))
    pairs = [(a, b) for a, b in itertools.combinations(range(count), 2)]
    chosen = draw(st.lists(st.sampled_from(pairs), unique=True, max_size=60)) if pairs else []
    edges = [Edge(hidden[a], hidden[b]) for a, b in chosen]
    nodes = draw(st.permutations(list(hidden)))
    return list(nodes), edges


@st.composite
def dags_with_path(draw: st.DrawFn) -> tuple[list[str], list[Edge], str, str]:
    """DAG con al menos un camino u → … → v, para cerrarlo con la arista v → u."""
    nodes, edges = draw(dags(min_nodes=2).filter(lambda g: len(g[1]) > 0))
    edge = draw(st.sampled_from(edges))
    start = edge.source
    end = draw(st.sampled_from(sorted(reachable(start, edges) - {start})))
    return nodes, edges, start, end


def _is_cycle(cycle: list[str], edges: list[Edge]) -> bool:
    pairs = {(e.source, e.target) for e in edges}
    return (
        len(cycle) >= 2
        and cycle[0] == cycle[-1]
        and all((a, b) in pairs for a, b in itertools.pairwise(cycle))
    )


@settings(max_examples=200)
@given(dags())
def test_topological_order_respects_every_edge(graph: tuple[list[str], list[Edge]]) -> None:
    nodes, edges = graph
    order = topological_order(nodes, edges)
    assert order is not None
    assert sorted(order) == sorted(nodes)
    position = {node: i for i, node in enumerate(order)}
    assert all(position[e.source] < position[e.target] for e in edges)
    assert find_cycle(nodes, edges) is None


@settings(max_examples=200)
@given(dags_with_path())
def test_a_back_edge_is_always_rejected_naming_a_real_cycle(
    graph: tuple[list[str], list[Edge], str, str],
) -> None:
    nodes, edges, start, end = graph
    closed = [*edges, Edge(end, start)]
    assert topological_order(nodes, closed) is None
    cycle = find_cycle(nodes, closed)
    assert cycle is not None
    assert _is_cycle(cycle, closed)


@settings(max_examples=150)
@given(dags())
def test_layout_never_overlaps_and_edges_go_forward(graph: tuple[list[str], list[Edge]]) -> None:
    nodes, edges = graph
    placed = layout(nodes, edges)
    boxes = list(placed.boxes.values())
    assert len(boxes) == len(nodes)
    for a, b in itertools.combinations(boxes, 2):
        apart_x = a.x + NODE_WIDTH <= b.x or b.x + NODE_WIDTH <= a.x
        apart_y = a.y + NODE_HEIGHT <= b.y or b.y + NODE_HEIGHT <= a.y
        assert apart_x or apart_y, (a, b)
    for box in boxes:
        assert box.x >= 0
        assert box.y >= 0
        assert box.x + NODE_WIDTH <= placed.width
        assert box.y + NODE_HEIGHT <= placed.height
    for edge in edges:
        assert placed.boxes[edge.source].layer < placed.boxes[edge.target].layer


@settings(max_examples=150)
@given(dags())
def test_ancestors_match_reachability(graph: tuple[list[str], list[Edge]]) -> None:
    nodes, edges = graph
    found = ancestors(nodes, edges)
    for node in nodes:
        expected = {other for other in nodes if other != node and node in reachable(other, edges)}
        assert found[node] == expected


def test_cycle_is_explained_in_order() -> None:
    nodes = ["inicio", "a", "b", "c"]
    edges = [Edge("inicio", "a"), Edge("a", "b"), Edge("b", "c"), Edge("c", "a")]
    assert find_cycle(nodes, edges) == ["a", "b", "c", "a"]
    [problem] = check_structure(nodes, edges, "inicio")
    assert problem.code == "cycle"
    assert problem.nodes == ("a", "b", "c")
    assert "a → b → c → a" in problem.message


def test_cycle_ignores_nodes_that_only_hang_from_it() -> None:
    nodes = ["x", "y", "colgado"]
    edges = [Edge("x", "y"), Edge("y", "x"), Edge("y", "colgado")]
    assert find_cycle(nodes, edges) == ["x", "y", "x"]


def test_structure_reports_unreachable_and_inputs_to_the_root() -> None:
    nodes = ["inicio", "a", "suelto"]
    edges = [Edge("inicio", "a"), Edge("a", "inicio")]
    assert check_structure(nodes, edges, "inicio")[0].code == "cycle"
    problems = check_structure(["inicio", "a", "suelto"], [Edge("inicio", "a")], "inicio")
    assert [(p.code, p.nodes) for p in problems] == [("unreachable", ("suelto",))]
    problems = check_structure(["inicio", "a"], [Edge("a", "inicio")], "inicio")
    assert {p.code for p in problems} == {"root_has_inputs", "unreachable"}


def test_structure_reports_unknown_nodes() -> None:
    [problem] = check_structure(["inicio"], [Edge("inicio", "fantasma")], "inicio")
    assert problem.code == "unknown_node"
    assert problem.nodes == ("fantasma",)


def test_references_only_to_ancestors() -> None:
    known = {"inicio", "a", "b"}
    allowed = frozenset({"inicio"})
    codes = {
        p.code: p.nodes for p in check_references("a", {"inicio", "b", "zz", "a"}, allowed, known)
    }
    assert codes == {
        "not_ancestor": ("a", "b"),
        "unknown_reference": ("a",),
        "self_reference": ("a",),
    }
    assert check_references("a", {"inicio"}, allowed, known) == []


def test_layout_of_an_empty_graph_and_a_cycle() -> None:
    assert layout([], []).boxes == {}
    with pytest.raises(ValueError, match="ciclos"):
        layout(["a", "b"], [Edge("a", "b"), Edge("b", "a")])
    with pytest.raises(ValueError, match="ciclo"):
        ancestors(["a", "b"], [Edge("a", "b"), Edge("b", "a")])


def test_barycenter_reduces_crossings_in_a_simple_case() -> None:
    # a1→b2 y a2→b1 se cruzan con el orden de entrada; el baricentro los descruza.
    nodes = ["r", "a1", "a2", "b1", "b2"]
    edges = [Edge("r", "a1"), Edge("r", "a2"), Edge("a1", "b2"), Edge("a2", "b1")]
    boxes = layout(nodes, edges).boxes
    assert (boxes["a1"].row < boxes["a2"].row) == (boxes["b2"].row < boxes["b1"].row)
