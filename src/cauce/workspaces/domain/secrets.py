"""Valores secretos del módulo: invitaciones y tokens de API.

Solo se guarda su SHA-256: son aleatorios y largos, así que no hace falta un hash lento.
"""

import hashlib
import secrets
import string

TOKEN_PREFIX = "cau_"  # noqa: S105 - prefijo público, no un secreto
_PREFIX_ALPHABET = string.ascii_lowercase + string.digits


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def new_api_token() -> tuple[str, str]:
    """Devuelve (token completo, prefijo visible). Ej.: `cau_k3x9p2ma_…`."""
    prefix = "".join(secrets.choice(_PREFIX_ALPHABET) for _ in range(8))
    return f"{TOKEN_PREFIX}{prefix}_{secrets.token_urlsafe(32)}", prefix


def looks_like_api_token(value: str) -> bool:
    return value.startswith(TOKEN_PREFIX) and len(value) < 100
