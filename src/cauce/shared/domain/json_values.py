"""JSON que PostgreSQL sí puede guardar.

`json.loads` acepta cosas que `jsonb` rechaza: NaN, infinito, el carácter nulo y mitades
sueltas de un par sustituto. Llegan de webhooks y de respuestas de otras APIs, y sin esto
harían fallar el guardado del paso o de la ejecución.
"""

import math
from typing import Any


def clean_json(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {clean_json(str(key)): clean_json(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [clean_json(item) for item in value]
    return value
