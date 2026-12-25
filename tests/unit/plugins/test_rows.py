"""Filas «dato = valor»: ida y vuelta sin perder nada."""

import json
from typing import Any

import pytest
from django.http import QueryDict
from hypothesis import given
from hypothesis import strategies as st

from cauce.plugins.api import (
    PLUGINS,
    config_form,
    parse_form,
    rows_for,
)
from cauce.shared.api import RowsError, from_rows, to_rows

names = st.text(min_size=1, max_size=8).filter(lambda t: t.strip() == t and "\\" not in t)
values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=12),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(names, inner, max_size=3),
    max_leaves=8,
)
objects = st.dictionaries(names, values, max_size=4)


@given(objects, st.booleans())
def test_round_trip(value: dict[str, Any], nested: bool) -> None:
    assert from_rows(to_rows(value, nested=nested), nested=nested) == value


def test_values_read_like_people_write_them() -> None:
    rows = [("total", "255"), ("listo", "true"), ("folio", "007"), ("precio", "1.10"), ("", "")]
    found = from_rows([*rows, ("saludo", "Hola, {{ trigger.body.nombre }}")])
    assert found == {
        "total": 255,
        "listo": True,
        "folio": "007",
        "precio": "1.10",
        "saludo": "Hola, {{ trigger.body.nombre }}",
    }
    assert to_rows({"folio": "255"}) == [("folio", '"255"')]
    assert from_rows([("n", "255")], strings=True) == {"n": "255"}


def test_nested_data_uses_dots() -> None:
    sample = {"body": {"cliente": "Ana", "total": 3}, "a.b": 1, "vacio": {}}
    rows = to_rows(sample, nested=True)
    assert rows == [("body.cliente", "Ana"), ("body.total", "3"), ("a\\.b", "1"), ("vacio", "{}")]
    assert from_rows(rows, nested=True) == sample


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([("a", "1"), ("a", "2")], "dos veces"),
        ([("", "1")], "sin nombre"),
        ([("a", "1"), ("a.b", "2")], "choca"),
    ],
)
def test_mistakes_are_explained(rows: list[tuple[str, str]], message: str) -> None:
    with pytest.raises(RowsError, match=message):
        from_rows(rows, nested=True)


def test_the_form_reads_rows_and_lines() -> None:
    spec = config_form(PLUGINS["datastore_insert"])
    data = QueryDict(
        "cfg-table=clientes&cfg-values-dato=correo&cfg-values-dato=&cfg-values-valor=a%40b.mx"
        "&cfg-values-valor="
    )
    assert parse_form(spec, data) == (
        {"table": "clientes", "values": {"correo": "a@b.mx"}},
        {},
    )
    assert rows_for(spec[1], {"correo": "a@b.mx"}) == [("correo", "a@b.mx")]
    labels = config_form(PLUGINS["github_issue"])
    for text in ("bug\n\nurgente\n", json.dumps(["bug", "urgente"])):
        parsed, errors = parse_form(labels, {"cfg-labels": text})
        assert (parsed["labels"], errors) == (["bug", "urgente"], {})


def test_required_rows_can_be_empty_but_optional_ones_are_left_out() -> None:
    insert = config_form(PLUGINS["datastore_insert"])
    query = config_form(PLUGINS["datastore_query"])
    assert parse_form(insert, QueryDict("cfg-values-dato="))[0]["values"] == {}
    assert "where" not in parse_form(query, QueryDict("cfg-where-dato="))[0]
