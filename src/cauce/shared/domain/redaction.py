"""Redacción de secretos (PLAN.md §8: «fuga de secretos en trazas»).

Cuando se descifra una credencial para usarla, sus valores se anotan en el contexto actual
(`remember_secrets`). Desde ese momento, cualquier log, error o salida que pase por
`redact` los muestra como «•••». `secret_scope` limita esa memoria a un bloque (un paso).
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

MASK = "•••"
# Un valor más corto reemplazaría texto común; las credenciales exigen al menos 8.
MIN_LENGTH = 6

# `None`: no hay bloque abierto. Así un secreto nunca queda anotado en el hilo para siempre.
_active: ContextVar[frozenset[str] | None] = ContextVar("cauce_active_secrets", default=None)


class NoSecretScopeError(RuntimeError):
    """Se descifró un secreto fuera de `secret_scope()`."""


def remember_secrets(values: Iterable[str]) -> None:
    current = _active.get()
    if current is None:
        raise NoSecretScopeError("Usa `with secret_scope():` antes de descifrar un secreto.")
    useful = {value for value in values if len(value) >= MIN_LENGTH}
    if useful:
        _active.set(current | useful)


def in_secret_scope() -> bool:
    return _active.get() is not None


def active_secrets() -> frozenset[str]:
    return _active.get() or frozenset()


@contextmanager
def secret_scope() -> Iterator[None]:
    """Un bloque (un paso del motor): al salir se olvidan los secretos anotados dentro."""
    token = _active.set(active_secrets())
    try:
        yield
    finally:
        _active.reset(token)


def redact(value: Any, secrets: Iterable[str] | None = None) -> Any:
    """Reemplaza los secretos en textos, también dentro de diccionarios y listas."""
    known = sorted(active_secrets() if secrets is None else set(secrets), key=len, reverse=True)
    known = [secret for secret in known if len(secret) >= MIN_LENGTH]
    return _redact(value, known) if known else value


def _redact(value: Any, secrets: list[str]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            if secret in value:
                value = value.replace(secret, MASK)
        return value
    if isinstance(value, dict):
        return {key: _redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_redact(item, secrets) for item in value)
    return value
