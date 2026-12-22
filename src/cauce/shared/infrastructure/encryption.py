"""Cifrado autenticado con rotación de llaves (PLAN.md §8, ADR 0005).

Fernet = AES-128-CBC + HMAC-SHA256. Las llaves vienen de `ENCRYPTION_KEYS`, separadas por
comas: la primera cifra y todas descifran, así se puede rotar sin perder nada.

Cada texto cifrado lleva dentro un **contexto** (por ejemplo `credential:<id>`) que se
comprueba al descifrar. Copiar el cifrado de una fila a otra no sirve: falla al abrirlo.
"""

import hashlib
import hmac
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

from cauce.shared.domain.errors import DecryptionError

__all__ = ["DecryptionError", "EncryptionConfigError", "Keyring", "Sealed", "get_keyring"]

_MAGIC = b"cauce1\x00"
_SEPARATOR = b"\x00"


class EncryptionConfigError(ValueError):
    """`ENCRYPTION_KEYS` falta, tiene una llave inválida o repetida."""


@dataclass(frozen=True, slots=True)
class Sealed:
    ciphertext: bytes
    key_id: str


def key_id(key: str) -> str:
    """Huella corta de una llave. Se guarda junto al cifrado para saber qué rotar."""
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def new_key() -> str:
    return Fernet.generate_key().decode()


def parse_keys(raw: str) -> list[str]:
    keys = [part.strip() for part in raw.split(",") if part.strip()]
    if not keys:
        raise EncryptionConfigError("ENCRYPTION_KEYS está vacía.")
    for position, key in enumerate(keys, start=1):
        try:
            Fernet(key)
        except ValueError as invalid:
            raise EncryptionConfigError(
                f"La llave {position} de ENCRYPTION_KEYS no es una llave Fernet válida "
                "(32 bytes en base64 url-safe). Genera una con "
                "`python manage.py generate_encryption_key`."
            ) from invalid
    if len({key_id(k) for k in keys}) != len(keys):
        raise EncryptionConfigError("ENCRYPTION_KEYS repite una llave.")
    return keys


def _frame(context: str, plaintext: bytes) -> bytes:
    if not context or "\x00" in context:
        raise ValueError("Contexto de cifrado inválido.")
    return _MAGIC + context.encode() + _SEPARATOR + plaintext


class Keyring:
    def __init__(self, keys: Sequence[str]) -> None:
        if not keys:
            raise EncryptionConfigError("Se necesita al menos una llave.")
        self._primary = Fernet(keys[0])
        self._all = MultiFernet([Fernet(key) for key in keys])
        self.primary_id = key_id(keys[0])
        self.key_ids = tuple(key_id(key) for key in keys)

    def seal(self, plaintext: bytes, context: str) -> Sealed:
        return Sealed(self._primary.encrypt(_frame(context, plaintext)), self.primary_id)

    def open(self, ciphertext: bytes | memoryview, context: str) -> bytes:
        try:
            payload = self._all.decrypt(bytes(ciphertext))
        except InvalidToken as invalid:
            raise DecryptionError("No se pudo descifrar con ninguna llave.") from invalid
        expected = _frame(context, b"")
        if not hmac.compare_digest(payload[: len(expected)], expected):
            raise DecryptionError("El cifrado pertenece a otro registro.")
        return payload[len(expected) :]

    def can_open(self, ciphertext: bytes | memoryview, context: str) -> bool:
        try:
            self.open(ciphertext, context)
        except DecryptionError:
            return False
        return True

    def reseal(self, ciphertext: bytes | memoryview, context: str) -> Sealed:
        """Descifra con cualquier llave y vuelve a cifrar con la principal."""
        return self.seal(self.open(ciphertext, context), context)


@dataclass(frozen=True, slots=True)
class Resealer:
    """Cómo rota y comprueba sus cifrados un módulo de una capa superior a la bóveda."""

    label: str
    reseal: Callable[[], int]
    count_stale: Callable[[], int]
    count_unreadable: Callable[[], int]  # los que no abre ninguna llave


# `rotate_encryption_keys` los recorre: así ningún cifrado queda fuera de la rotación.
RESEALERS: dict[str, Resealer] = {}


def get_keyring() -> Keyring:
    """Se arma en cada uso (es barato) para respetar `override_settings` en pruebas."""
    return Keyring(settings.ENCRYPTION_KEYS)
