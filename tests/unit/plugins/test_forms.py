"""Formularios generados desde el esquema de cada plugin."""

from cauce.plugins.api import PLUGINS, FormField, config_form, initial_values, parse_form


def fields(key: str) -> dict[str, FormField]:
    return {f.name: f for f in config_form(PLUGINS[key])}


def test_field_kinds_follow_the_schema() -> None:
    http = fields("http_request")
    assert http["method"].kind == "choice"
    assert ("POST", "POST") in http["method"].choices
    assert http["url"].kind == "text"
    assert http["url"].required
    assert http["headers"].kind == "rows"
    assert http["fail_on_error"].kind == "boolean"
    assert fields("wait")["seconds"].kind == "integer"
    assert fields("send_email")["text"].kind == "textarea"
    assert fields("condition")["value"].kind == "text"  # plantilla, no JSON
    assert [f.name for f in config_form(PLUGINS["trigger"])] == ["sample"]


def test_round_trip() -> None:
    spec = config_form(PLUGINS["http_request"])
    config = {
        "method": "PUT",
        "url": "https://a.com",
        "headers": {"X": "1"},
        "fail_on_error": False,
    }
    shown = initial_values(spec, config)
    posted = {f"cfg-{k}": v for k, v in shown.items()}
    parsed, errors = parse_form(spec, posted)
    assert errors == {}
    assert parsed["method"] == "PUT"
    assert parsed["headers"] == {"X": "1"}
    assert parsed["fail_on_error"] is False
    assert PLUGINS["http_request"].config_errors(parsed) == {}


def test_parse_errors_and_empty_optional_fields() -> None:
    spec = config_form(PLUGINS["datastore_query"])
    parsed, errors = parse_form(spec, {"cfg-table": "t", "cfg-where": "{mal", "cfg-limit": "x"})
    assert set(errors) == {"where", "limit"}
    parsed, errors = parse_form(spec, {"cfg-table": "t", "cfg-where": "", "cfg-limit": ""})
    assert (parsed, errors) == ({"table": "t"}, {})


def test_errors_are_in_spanish_with_titles_on_publish() -> None:
    info = PLUGINS["wait"]
    assert info.config_errors({"seconds": 0}) == {"seconds": "Mínimo 1."}
    assert info.config_messages({"seconds": 0})[0].endswith("Mínimo 1.")
    assert info.config_messages({"seconds": 0})[0] != "seconds: Mínimo 1."
