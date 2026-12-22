"""Propiedad: para cualquier DAG y cualquier entrada, el motor hace lo mismo que un oráculo
de pocas líneas. Un paso corre si y solo si alguna arista entrante se tomó; si no, se salta."""

from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cauce.engine.infrastructure.models import Run
from tests.integration.engine.conftest import Harness, edge, node, steps

pytestmark = pytest.mark.django_db

CONDITIONS = ["", "trigger.flags[0]", "not trigger.flags[0]", "trigger.flags[1]"]


@st.composite
def graphs(draw: st.DrawFn) -> tuple[list[str], list[tuple[str, str, str]], list[bool]]:
    keys = ["inicio"] + [f"n{i}" for i in range(draw(st.integers(1, 6)))]
    edges = []
    for index, key in enumerate(keys[1:], start=1):
        parents = draw(st.lists(st.sampled_from(keys[:index]), min_size=1, max_size=3, unique=True))
        edges += [(parent, key, draw(st.sampled_from(CONDITIONS))) for parent in parents]
    flags = draw(st.lists(st.booleans(), min_size=2, max_size=2))
    return keys, edges, flags


def oracle(keys: list[str], edges: list[tuple[str, str, str]], flags: list[bool]) -> dict[str, str]:
    data = SimpleNamespace(flags=flags)
    status = {"inicio": "succeeded"}
    for key in keys[1:]:
        taken = any(
            status[source] == "succeeded" and (not cond or eval(cond, {}, {"trigger": data}))  # noqa: S307
            for source, target, cond in edges
            if target == key
        )
        status[key] = "succeeded" if taken else "skipped"
    return status


@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(graphs())
def test_engine_matches_the_oracle(
    harness: Harness, graph: tuple[list[str], list[tuple[str, str, str]], list[bool]]
) -> None:
    keys, edges, flags = graph
    run = harness.run(
        *(node(key) for key in keys[1:]),
        data={"flags": flags},
        edges=tuple(edge(s, t, condition=c) for s, t, c in edges),
    )
    found = {key: step.status for key, step in steps(run).items()}
    assert found == oracle(keys, edges, flags)
    assert Run.objects.get(id=run.id).status == "succeeded"
    assert all(step.attempts <= 1 for step in steps(run).values())
