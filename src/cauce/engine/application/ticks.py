"""Trabajo de cada minuto que aportan módulos de capas superiores (horarios, avisos al borde).

El reconciliador corre en Beat, en la agenda embebida o al despertar; todos llaman a `tick`,
así un módulo se registra una vez y no necesita saber cuál de los tres está en uso.
"""

from collections.abc import Callable

import structlog

from cauce.engine.application.engine import Engine

log = structlog.get_logger("cauce.engine")

_hooks: dict[str, Callable[[], object]] = {}


def every_minute(name: str, hook: Callable[[], object]) -> None:
    """Registrar otra vez el mismo nombre lo reemplaza."""
    _hooks[name] = hook


def tick(engine: Engine) -> dict[str, int]:
    summary = engine.reconcile()
    for name, hook in _hooks.items():
        try:
            hook()
        except Exception:  # un aporte que falla no detiene a los demás
            log.exception("tick_hook_failed", hook=name)
    return summary
