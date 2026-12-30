"""Código corto que llega por correo. Vale para una sola visita: la que lo pidió.

Seis dígitos se adivinan con un millón de intentos, así que cada código admite cinco, vence
pronto y cada correo tiene un tope diario de fallos. El botón del correo sigue sirviendo.
"""

import secrets
from datetime import timedelta

LENGTH = 6
LIFETIME = timedelta(minutes=15)
MAX_TRIES = 5
FAILURE_WINDOW = timedelta(hours=24)
MAX_FAILURES_PER_EMAIL = 15

RESET = "reset"
VERIFY = "verify"


def new_code() -> str:
    return f"{secrets.randbelow(10**LENGTH):0{LENGTH}d}"


def clean_code(text: str) -> str:
    """Acepta «482 913» y «482-913». Vacío si no son seis dígitos."""
    digits = "".join(c for c in text if c not in " -\t\r\n\u00a0")
    return digits if len(digits) == LENGTH and digits.isascii() and digits.isdigit() else ""
