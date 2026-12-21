from cauce.shared.infrastructure.encryption import get_keyring


class KeyringCipher:
    """Adaptador del puerto `Cipher` sobre las llaves de `ENCRYPTION_KEYS`."""

    @property
    def primary_id(self) -> str:
        return get_keyring().primary_id

    def seal(self, plaintext: bytes, context: str) -> tuple[bytes, str]:
        sealed = get_keyring().seal(plaintext, context)
        return sealed.ciphertext, sealed.key_id

    def open(self, ciphertext: bytes, context: str) -> bytes:
        return get_keyring().open(ciphertext, context)
