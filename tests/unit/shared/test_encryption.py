"""Cifrado con contexto y varias llaves (PLAN.md §8, ADR 0005)."""

import base64

import pytest
from cryptography.fernet import Fernet

from cauce.shared.infrastructure.encryption import (
    DecryptionError,
    EncryptionConfigError,
    Keyring,
    key_id,
    new_key,
    parse_keys,
)

OLD, NEW = new_key(), new_key()


def test_seal_and_open_roundtrip() -> None:
    keyring = Keyring([OLD])
    sealed = keyring.seal(b"xoxb-valor", "credential:1")
    assert sealed.key_id == key_id(OLD) == keyring.primary_id
    assert b"xoxb-valor" not in sealed.ciphertext
    assert keyring.open(sealed.ciphertext, "credential:1") == b"xoxb-valor"


def test_ciphertext_from_another_row_does_not_open() -> None:
    """Copiar el cifrado de la fila 1 a la fila 2 no sirve: el contexto va dentro."""
    keyring = Keyring([OLD])
    sealed = keyring.seal(b"secreto", "credential:1")
    with pytest.raises(DecryptionError):
        keyring.open(sealed.ciphertext, "credential:2")
    with pytest.raises(DecryptionError):
        keyring.open(sealed.ciphertext, "credential:")


def test_tampered_ciphertext_is_rejected() -> None:
    keyring = Keyring([OLD])
    raw = bytearray(keyring.seal(b"secreto", "c").ciphertext)
    raw[-5] ^= 1
    with pytest.raises(DecryptionError):
        keyring.open(bytes(raw), "c")


def test_plain_fernet_without_context_is_rejected() -> None:
    with pytest.raises(DecryptionError):
        Keyring([OLD]).open(Fernet(OLD).encrypt(b"secreto"), "c")


def test_rotation_reads_old_and_writes_with_new() -> None:
    sealed = Keyring([OLD]).seal(b"secreto", "c")
    both = Keyring([NEW, OLD])
    assert both.open(sealed.ciphertext, "c") == b"secreto"
    fresh = both.reseal(sealed.ciphertext, "c")
    assert fresh.key_id == key_id(NEW)
    assert Keyring([NEW]).open(fresh.ciphertext, "c") == b"secreto"
    with pytest.raises(DecryptionError):
        Keyring([NEW]).open(sealed.ciphertext, "c")


def test_invalid_context_is_refused() -> None:
    with pytest.raises(ValueError, match="Contexto"):
        Keyring([OLD]).seal(b"x", "a\x00b")
    with pytest.raises(ValueError, match="Contexto"):
        Keyring([OLD]).seal(b"x", "")


def test_parse_keys() -> None:
    assert parse_keys(f" {NEW} , {OLD} ,") == [NEW, OLD]
    with pytest.raises(EncryptionConfigError, match="vacía"):
        parse_keys(" , ")
    with pytest.raises(EncryptionConfigError, match="llave 2"):
        parse_keys(f"{NEW},no-es-una-llave")
    with pytest.raises(EncryptionConfigError, match="repite"):
        parse_keys(f"{NEW},{NEW}")
    with pytest.raises(EncryptionConfigError):
        Keyring([])


def test_new_keys_are_valid_fernet_keys() -> None:
    assert len(base64.urlsafe_b64decode(new_key())) == 32
    assert new_key() != new_key()
