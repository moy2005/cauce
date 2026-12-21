import pytest

from cauce.templating.api import (
    TemplateProblemError,
    expression_references,
    template_references,
    value_references,
)


def test_finds_steps_in_expressions_filters_and_blocks() -> None:
    text = (
        "Hola {{ nodes.usuario.output.nombre | upper }} "
        "{% if nodes.validar.output.ok %}{{ nodes['pedido'].output.id }}{% endif %}"
    )
    assert template_references(text) == {"usuario", "validar", "pedido"}


def test_plain_text_and_other_variables_cite_nothing() -> None:
    assert template_references("sin plantilla") == frozenset()
    assert template_references("{{ trigger.body.email }}") == frozenset()


@pytest.mark.parametrize(
    "text",
    ["{{ nodes[variable].output }}", "{{ nodes }}", "{{ nodes.a.output ", "x" * 9000 + "{{ a }}"],
)
def test_rejects_what_cannot_be_checked_before_running(text: str) -> None:
    with pytest.raises(TemplateProblemError):
        template_references(text)


def test_conditions_are_bare_expressions() -> None:
    assert expression_references("nodes.a.output.total > 10 and nodes.b.output.ok") == {"a", "b"}
    assert expression_references("  ") == frozenset()
    with pytest.raises(TemplateProblemError, match="sin"):
        expression_references("{{ nodes.a.output }}")


def test_walks_nested_json() -> None:
    config = {
        "url": "https://x/{{ nodes.a.output.id }}",
        "body": [{"k": "{{ nodes.b.output }}"}, 3],
    }
    assert value_references(config) == {"a", "b"}
