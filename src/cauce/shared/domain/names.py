"""Nombres pensados para leerse, no para programar."""


def step_name(key: str) -> str:
    """La clave de un paso, para leerla: «guardar_pedido» → «Guardar pedido»."""
    words = key.replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:]
