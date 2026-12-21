"""Redacción: un secreto en uso nunca llega a un log ni a una salida."""

import pytest
import structlog

from cauce.shared.domain.redaction import (
    MASK,
    NoSecretScopeError,
    active_secrets,
    redact,
    remember_secrets,
    secret_scope,
)
from cauce.shared.infrastructure.logging import redact_active_secrets


def test_redacts_nested_values() -> None:
    value = {"a": "token=abcdef123 fin", "b": ["abcdef123", ("x", "abcdef123")], "n": 3}
    assert redact(value, ["abcdef123"]) == {
        "a": f"token={MASK} fin",
        "b": [MASK, ("x", MASK)],
        "n": 3,
    }


def test_longest_secret_first() -> None:
    assert redact("abcdefgh-ijkl", ["abcdefgh", "abcdefgh-ijkl"]) == MASK


def test_short_values_are_ignored() -> None:
    assert redact("la casa es azul", ["casa"]) == "la casa es azul"


def test_scope_forgets_secrets_at_the_end() -> None:
    with secret_scope():
        remember_secrets(["secreto-del-paso", "abc"])
        assert active_secrets() == {"secreto-del-paso"}
        assert redact("falló con secreto-del-paso") == f"falló con {MASK}"
    assert active_secrets() == frozenset()
    assert redact("secreto-del-paso") == "secreto-del-paso"


def test_remembering_outside_a_scope_is_refused() -> None:
    with pytest.raises(NoSecretScopeError):
        remember_secrets(["secreto-sin-bloque"])
    assert active_secrets() == frozenset()


def test_nested_scopes_restore_the_outer_one() -> None:
    with secret_scope():
        remember_secrets(["secreto-externo"])
        with secret_scope():
            remember_secrets(["secreto-interno"])
            assert active_secrets() == {"secreto-externo", "secreto-interno"}
        assert active_secrets() == {"secreto-externo"}


def test_log_processor_redacts_active_secrets() -> None:
    with secret_scope():
        remember_secrets(["xoxb-123456789"])
        event = redact_active_secrets(
            None, "info", {"event": "error al llamar con xoxb-123456789", "status": 401}
        )
    assert event == {"event": f"error al llamar con {MASK}", "status": 401}


def test_configured_logging_hides_active_secret(caplog: pytest.LogCaptureFixture) -> None:
    with secret_scope():
        remember_secrets(["valor-muy-secreto-42"])
        structlog.get_logger("prueba").warning("respuesta", body="eco: valor-muy-secreto-42")
    assert "respuesta" in caplog.text
    assert "valor-muy-secreto-42" not in caplog.text
    assert MASK in caplog.text
