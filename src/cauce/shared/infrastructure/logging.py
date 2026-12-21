"""Enmascarado de datos sensibles en los logs.

Dos barreras: `mask_sensitive` oculta campos con nombres delicados («password», «token»…)
y correos; `redact_active_secrets` reemplaza por «•••» cualquier valor de una credencial
descifrada en este contexto, aunque aparezca dentro de un mensaje o de un error.
"""

import re
from collections.abc import MutableMapping
from typing import Any

from cauce.shared.domain.redaction import redact

SENSITIVE_KEY_PARTS = (
    "password",
    "token",
    "secret",
    "authorization",
    "cookie",
    "api_key",
    "signature",
    "credential",
)
EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
HIDDEN = "[oculto]"


def _mask(key: str, value: Any) -> Any:
    if any(part in key.lower() for part in SENSITIVE_KEY_PARTS):
        return HIDDEN
    if isinstance(value, str):
        return EMAIL_PATTERN.sub("[correo]", value)
    if isinstance(value, dict):
        return {str(k): _mask(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_mask(key, item) for item in value]
    return value


def mask_sensitive(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key, value in list(event_dict.items()):
        event_dict[key] = _mask(key, value)
    return event_dict


def redact_active_secrets(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key, value in list(event_dict.items()):
        event_dict[key] = redact(value)
    return event_dict
