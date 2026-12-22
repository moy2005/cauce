"""Cuándo y cuánto esperar antes de reintentar un paso (PLAN.md §5, «Reintentos»)."""

from collections.abc import Callable

BASE_S = 5.0
CAP_S = 600.0
MAX_RETRY_AFTER_S = 3600.0


def backoff(
    attempt: int,
    *,
    random: Callable[[], float],
    retry_after: float | None = None,
    base: float = BASE_S,
    cap: float = CAP_S,
) -> float:
    """Segundos de espera tras el intento `attempt` (1, 2, …), con *full jitter*.

    `random(0, min(tope, base · 2^(intento-1)))`. Si el servicio pidió esperar
    (`Retry-After`), se respeta, con un máximo de una hora.
    """
    if retry_after is not None and retry_after > 0:
        return min(retry_after, MAX_RETRY_AFTER_S)
    ceiling = min(cap, base * 2.0 ** max(attempt - 1, 0))
    return float(random() * ceiling)


def can_retry(attempts_done: int, retry_max: int) -> bool:
    """`retry_max` son reintentos: con 3 hay hasta 4 intentos en total."""
    return attempts_done <= retry_max
