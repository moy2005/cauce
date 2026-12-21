"""Suite SSTI: el sandbox de plantillas (PLAN.md §6, ADR 0006)."""

import contextlib
import time
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cauce.templating.api import (
    MAX_RESULT_LENGTH,
    MAX_TEMPLATE_LENGTH,
    TemplateProblemError,
    TemplateRenderError,
    evaluate,
    render,
    render_value,
)

CTX: dict[str, Any] = {
    "trigger": {"body": {"email": "ana@ejemplo.com", "total": 12, "lista": [3, 1, 2]}},
    "nodes": {"armar": {"output": {"texto": "hola", "ok": True}}},
}


class TestRender:
    def test_text_with_variables(self) -> None:
        assert render("Para {{ trigger.body.email }}: {{ nodes.armar.output.texto }}", CTX) == (
            "Para ana@ejemplo.com: hola"
        )

    def test_only_an_expression_keeps_its_type(self) -> None:
        assert render("{{ trigger.body.total }}", CTX) == 12
        assert render("  {{ trigger.body.lista }} ", CTX) == [3, 1, 2]
        assert render("{{ nodes.armar.output.ok }}", CTX) is True
        assert render("{{ trigger.body.total }} €", CTX) == "12 €"

    def test_allowed_filters_and_loops(self) -> None:
        assert render("{{ trigger.body.email | upper }}", CTX) == "ANA@EJEMPLO.COM"
        assert render("{{ trigger.body.lista | sort | join(',') }}", CTX) == "1,2,3"
        assert render("{% for n in trigger.body.lista %}{{ n }}{% endfor %}", CTX) == "312"
        assert render("{{ trigger.body.falta | default('x') }}", CTX) == "x"

    def test_missing_data_is_an_error_not_an_empty_string(self) -> None:
        with pytest.raises(TemplateRenderError, match="Dato inexistente"):
            render("Hola {{ trigger.body.nombre }}", CTX)

    def test_syntax_errors_are_explained(self) -> None:
        with pytest.raises(TemplateProblemError):
            render("{{ trigger.body.email ", CTX)

    def test_render_value_walks_dicts_and_lists_but_not_keys(self) -> None:
        value = {
            "{{ x }}": ["{{ trigger.body.total }}", 5, {"a": "{{ nodes.armar.output.texto }}"}]
        }
        assert render_value(value, CTX) == {"{{ x }}": [12, 5, {"a": "hola"}]}

    def test_evaluate(self) -> None:
        assert evaluate("trigger.body.total > 10", CTX) is True
        assert evaluate("", CTX) is True
        assert evaluate("trigger.body.email.endswith('@otro.com')", CTX) is False


# Cargas típicas de SSTI en Jinja2: ninguna debe llegar a Python.
PAYLOADS = [
    "{{ ''.__class__.__mro__[1].__subclasses__() }}",
    "{{ trigger.__class__ }}",
    "{{ cycler.__init__.__globals__.os.popen('id').read() }}",
    "{{ lipsum.__globals__['os'].popen('id').read() }}",
    "{{ config.items() }}",
    "{{ self.__init__.__globals__ }}",
    "{{ request.application.__globals__ }}",
    "{{ namespace.__init__.__globals__ }}",
    "{{ range(10) | list }}",
    "{{ trigger.body.lista.append(4) }}",
    "{{ trigger.body.update({'a': 1}) }}",
    "{{ ''|attr('__class__') }}",
    "{% set x = trigger.body.lista.pop() %}{{ x }}",
    "{{ trigger.body.lista | map('__class__') | list }}",
    "{% import 'os' as os %}",
    "{% include '/etc/passwd' %}",
    "{% extends '/etc/passwd' %}",
    "{{ 'a'|format_map({}) }}",
    "{{ dict(a=1) }}",
]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_ssti_payloads_are_blocked(payload: str) -> None:
    with pytest.raises(TemplateProblemError):
        render(payload, CTX)
    assert CTX["trigger"]["body"]["lista"] == [3, 1, 2]  # nada cambió


class TestLimits:
    def test_template_size(self) -> None:
        with pytest.raises(TemplateProblemError):
            render("x" * MAX_TEMPLATE_LENGTH + "{{ 1 }}", CTX)
        # Un texto sin plantilla se devuelve tal cual: su tamaño lo limita el campo.
        assert render("x" * (MAX_TEMPLATE_LENGTH + 1), CTX) == "x" * (MAX_TEMPLATE_LENGTH + 1)

    def test_result_size(self) -> None:
        with pytest.raises(TemplateRenderError):
            render("{{ 'a' * 300000 }}", CTX)
        with pytest.raises(TemplateRenderError):
            render(
                "{% for i in trigger.body.lista %}" + "x" * 8000 + "{% endfor %}" * 1,
                {"trigger": {"body": {"lista": list(range(40))}}},
            )
        assert len(render("{{ 'a' * 1000 }}", CTX)) == 1000
        assert MAX_RESULT_LENGTH == 256 * 1024

    def test_huge_powers_are_refused(self) -> None:
        with pytest.raises(TemplateRenderError):
            render("{{ 9 ** 9999999 }}", CTX)
        assert render("{{ 2 ** 10 }}", CTX) == 1024

    def test_time_limit(self) -> None:
        busy = {"x": list(range(2000))}
        loop = "{% for b in x %}{% if a == b %}{% endif %}{% endfor %}"
        start = time.perf_counter()
        with pytest.raises(TemplateRenderError, match="tard"):
            render("{% for a in x %}" + loop + "{% endfor %}", busy)
        assert time.perf_counter() - start < 2


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=200))
def test_any_text_renders_or_fails_cleanly(source: str) -> None:
    with contextlib.suppress(TemplateProblemError):
        render(source, CTX)
