"""Códigos de respaldo y huellas de valores secretos.

Solo se guarda el hash: si alguien lee la base, no puede usar los códigos.
Son valores aleatorios largos, así que SHA-256 basta; no hace falta un hash lento.
"""

import hashlib
import secrets

# Sin 0/O ni 1/I/L, que se confunden al copiar a mano.
BACKUP_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
BACKUP_CODE_COUNT = 10
BACKUP_GROUP = 5


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_backup_codes(count: int = BACKUP_CODE_COUNT) -> list[str]:
    def one() -> str:
        chars = "".join(secrets.choice(BACKUP_ALPHABET) for _ in range(BACKUP_GROUP * 2))
        return f"{chars[:BACKUP_GROUP]}-{chars[BACKUP_GROUP:]}"

    return [one() for _ in range(count)]


def normalize_backup_code(value: str) -> str:
    """Acepta mayúsculas, espacios y el guion opcional."""
    chars = "".join(c for c in value.lower() if c in BACKUP_ALPHABET)
    if len(chars) != BACKUP_GROUP * 2:
        return ""
    return f"{chars[:BACKUP_GROUP]}-{chars[BACKUP_GROUP:]}"


def email_key(email: str) -> str:
    """Identifica una cuenta en la bitácora de intentos sin guardar el correo en claro."""
    return hash_secret(email.strip().lower())[:40]
