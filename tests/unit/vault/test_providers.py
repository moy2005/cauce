"""Validación de cada proveedor de credenciales."""

import base64

import pytest

from cauce.vault.domain.errors import InvalidCredentialError
from cauce.vault.domain.providers import PROVIDERS, hint, secrets_of, validate

VALID = {
    "http_bearer": {"token": "tok_1234567890abcdef"},
    "http_header": {"header_name": "X-Api-Key", "header_value": "k_1234567890abcdef"},
    "http_basic": {"username": "ana", "password": "una-clave-larga"},
    "smtp": {
        "host": "smtp.empresa.mx",
        "port": "587",
        "security": "starttls",
        "username": "avisos@empresa.mx",
        "password": "clave-smtp-larga",
    },
    "email_api": {"service": "resend", "api_key": "re_1234567890abcdef"},
    "slack": {"webhook_url": "https://hooks.slack.com/services/T000/B000/XXXXXXXX"},
    "discord": {"webhook_url": "https://discord.com/api/webhooks/1/abcdefghij"},
    "telegram": {"bot_token": "123456789:" + "A" * 35},
    "github": {"token": "ghp_" + "a" * 36},
}


def test_every_provider_has_a_valid_example() -> None:
    assert set(VALID) == set(PROVIDERS)


@pytest.mark.parametrize("key", list(PROVIDERS))
def test_valid_values_pass(key: str) -> None:
    provider = PROVIDERS[key]
    clean = validate(provider, VALID[key])
    assert set(clean) == {spec.name for spec in provider.fields}
    assert any(spec.is_secret for spec in provider.fields)


@pytest.mark.parametrize("key", list(PROVIDERS))
def test_missing_values_fail_per_field(key: str) -> None:
    provider = PROVIDERS[key]
    with pytest.raises(InvalidCredentialError) as error:
        validate(provider, {})
    required = {spec.name for spec in provider.fields if not spec.default}
    assert set(error.value.fields) == required


@pytest.mark.parametrize(
    ("key", "field", "value", "message"),
    [
        ("http_bearer", "token", "corto", "al menos 8"),
        ("http_bearer", "token", " tok_1234567890 ", "espacios"),
        ("http_bearer", "token", "tok_123456\n7890", "saltos"),
        ("http_header", "header_name", "X Api Key", "sin espacios"),
        ("smtp", "port", "70000", "puerto"),
        ("smtp", "port", "abc", "puerto"),
        ("smtp", "host", "smtp://servidor", "nombre del servidor"),
        ("smtp", "security", "ninguna", "opción"),
        ("slack", "webhook_url", "https://evil.example/hooks.slack.com/x", "hooks.slack.com"),
        ("slack", "webhook_url", "https://hooks.slack.com/", "hooks.slack.com"),
        ("discord", "webhook_url", "http://discord.com/api/webhooks/1/abc", "discord.com"),
        ("telegram", "bot_token", "no-es-un-token-de-bot", "Telegram"),
        ("http_basic", "username", "x" * 256, "hasta 255"),
    ],
)
def test_invalid_values(key: str, field: str, value: str, message: str) -> None:
    values = {**VALID[key], field: value}
    with pytest.raises(InvalidCredentialError) as error:
        validate(PROVIDERS[key], values)
    assert message in error.value.fields[field]


def test_defaults_fill_optional_fields() -> None:
    values = {k: v for k, v in VALID["smtp"].items() if k not in {"port", "security"}}
    clean = validate(PROVIDERS["smtp"], values)
    assert (clean["port"], clean["security"]) == ("587", "starttls")


def test_hint_shows_last_four_only_of_long_secrets() -> None:
    assert hint(PROVIDERS["github"], VALID["github"]) == "aaaa"
    assert hint(PROVIDERS["github"], {"token": "corto123"}) == ""


def test_secrets_include_derived_forms() -> None:
    found = secrets_of(PROVIDERS["http_basic"], VALID["http_basic"])
    assert "una-clave-larga" in found
    assert base64.b64encode(b"ana:una-clave-larga").decode() in found
    assert "ana" not in found
    slack = secrets_of(PROVIDERS["slack"], VALID["slack"])
    assert "https%3A%2F%2Fhooks.slack.com%2Fservices%2FT000%2FB000%2FXXXXXXXX" in slack
