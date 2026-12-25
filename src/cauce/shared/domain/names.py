"""Nombres pensados para leerse, no para programar."""

import re
import unicodedata

MAX_KEY = 40
KEY = re.compile(r"[a-z][a-z0-9_]*")


def step_name(key: str) -> str:
    """La clave de un paso, para leerla: «guardar_pedido» → «Guardar pedido»."""
    words = key.replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:]


def key_of(name: str) -> str:
    """La clave que sale de un nombre escrito a mano: «Guardar pedido» → «guardar_pedido».

    Una clave ya válida queda igual. Un nombre sin letras ni números da una clave vacía.
    """
    plain = unicodedata.normalize("NFKD", name.strip()).encode("ascii", "ignore").decode().lower()
    key = re.sub(r"[^a-z0-9]+", "_", plain).strip("_") if not KEY.fullmatch(plain) else plain
    if key and not key[0].isalpha():
        key = f"paso_{key}"
    return key[:MAX_KEY].rstrip("_") if len(key) > MAX_KEY else key
