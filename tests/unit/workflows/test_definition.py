"""Validación de definiciones: borrador vs publicación, y huella estable."""

from uuid import uuid4

from hypothesis import given
from hypothesis import strategies as st

from cauce.plugins.api import PLUGINS
from cauce.workflows.domain.definition import (
    Definition,
    EdgeSpec,
    NodeSpec,
    definition_hash,
    draft_problems,
    publish_problems,
    put_edge,
    put_node,
    remove_edge,
    remove_node,
    starter,
)


def _flow(*extra: NodeSpec, edges: tuple[EdgeSpec, ...] = ()) -> Definition:
    return Definition(nodes=(*starter().nodes, *extra), edges=edges)


def _codes(problems: list) -> set[str]:  # type: ignore[type-arg]
    return {p.code for p in problems}


def test_a_simple_chain_can_be_published() -> None:
    flow = _flow(
        NodeSpec("armar", "transform", {"output": {"texto": "{{ nodes.inicio.output.email }}"}}),
        edges=(EdgeSpec("inicio", "armar"),),
    )
    assert draft_problems(flow, PLUGINS) == []
    assert publish_problems(flow, PLUGINS) == []


def test_draft_rejects_malformed_steps() -> None:
    flow = _flow(
        NodeSpec("Mal Clave", "no_existe"),
        NodeSpec("slack", "slack_message"),
        NodeSpec("x", "transform", credential_id=uuid4(), on_error="?", retry_max=99, timeout_s=0),
        NodeSpec("x", "transform", {"a": "b" * 20_000}),
    )
    assert _codes(draft_problems(flow, PLUGINS)) >= {
        "invalid_key",
        "unknown_plugin",
        "missing_credential",
        "unexpected_credential",
        "invalid_on_error",
        "invalid_retries",
        "invalid_timeout",
        "duplicate_key",
        "config_too_large",
    }


def test_draft_rejects_bad_edges_and_cycles() -> None:
    flow = _flow(
        NodeSpec("a", "transform"),
        NodeSpec("b", "transform"),
        edges=(
            EdgeSpec("inicio", "a"),
            EdgeSpec("a", "b"),
            EdgeSpec("b", "a"),
            EdgeSpec("a", "a"),
            EdgeSpec("a", "b", kind="raro"),
            EdgeSpec("inicio", "a"),
            EdgeSpec("inicio", "b", condition="x" * 1001),
        ),
    )
    problems = draft_problems(flow, PLUGINS)
    assert _codes(problems) >= {
        "cycle",
        "invalid_edge_kind",
        "duplicate_edge",
        "condition_too_long",
    }
    assert ("a",) in [p.nodes for p in problems if p.code == "cycle"]
    unknown = draft_problems(_flow(edges=(EdgeSpec("inicio", "nadie"),)), PLUGINS)
    assert _codes(unknown) == {"unknown_node"}


def test_too_many_nodes_and_edges() -> None:
    many = Definition(nodes=tuple(NodeSpec(f"n{i}", "transform") for i in range(101)))
    assert "too_many_nodes" in _codes(draft_problems(many, PLUGINS))
    edges = tuple(EdgeSpec("inicio", f"n{i}", condition=str(i)) for i in range(301))
    assert "too_many_edges" in _codes(draft_problems(Definition(edges=edges), PLUGINS))


def test_publish_needs_one_root_everything_reachable_and_ancestor_references() -> None:
    assert _codes(publish_problems(Definition(), PLUGINS)) == {"root_count"}
    two_roots = _flow(NodeSpec("otro", "trigger"))
    assert _codes(publish_problems(two_roots, PLUGINS)) == {"root_count"}
    loose = _flow(NodeSpec("suelto", "transform"))
    assert _codes(publish_problems(loose, PLUGINS)) == {"unreachable"}
    sideways = _flow(
        NodeSpec("a", "transform", {"output": {"x": "{{ nodes.b.output }}"}}),
        NodeSpec("b", "transform", {"output": {"x": "{{ nodes[algo] }}"}}),
        edges=(
            EdgeSpec("inicio", "a"),
            EdgeSpec("inicio", "b", condition="nodes.a.output.ok"),
            EdgeSpec("a", "b", condition="{{ x }}"),
        ),
    )
    problems = publish_problems(sideways, PLUGINS)
    assert _codes(problems) == {"not_ancestor", "template_error"}
    assert ("a", "b") in [p.nodes for p in problems]


def test_condition_may_use_its_own_source() -> None:
    flow = _flow(
        NodeSpec("a", "transform"),
        NodeSpec("b", "transform"),
        edges=(EdgeSpec("inicio", "a"), EdgeSpec("a", "b", condition="nodes.a.output.ok")),
    )
    assert publish_problems(flow, PLUGINS) == []


def test_renaming_a_step_moves_its_edges() -> None:
    flow = _flow(NodeSpec("a", "transform"), edges=(EdgeSpec("inicio", "a"),))
    renamed = put_node(flow, NodeSpec("b", "transform"), replacing="a")
    assert renamed.keys == ["inicio", "b"]
    assert renamed.edges == (EdgeSpec("inicio", "b"),)
    assert remove_node(renamed, "b") == starter()
    again = put_edge(renamed, EdgeSpec("inicio", "b", condition="nodes.inicio.output"))
    assert len(again.edges) == 1
    assert remove_edge(again, ("inicio", "b", "success")).edges == ()


@given(st.permutations(range(4)), st.permutations(range(3)))
def test_hash_ignores_order(node_order: list[int], edge_order: list[int]) -> None:
    nodes = [*starter().nodes, *(NodeSpec(f"p{i}", "transform", {"i": i}) for i in range(3))]
    edges = [EdgeSpec("inicio", f"p{i}") for i in range(3)]
    base = Definition(tuple(nodes), tuple(edges))
    shuffled = Definition(tuple(nodes[i] for i in node_order), tuple(edges[i] for i in edge_order))
    assert definition_hash(base) == definition_hash(shuffled)
    changed = put_node(base, NodeSpec("p0", "transform", {"i": 99}), replacing="p0")
    assert definition_hash(changed) != definition_hash(base)
