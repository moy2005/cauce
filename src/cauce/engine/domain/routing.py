"""Qué aristas salientes se toman al terminar un paso (ADR 0003).

Cada paso guarda dos contadores: aristas entrantes **por resolver** y aristas **tomadas**.
Cuando ya no quedan por resolver, el paso corre si se tomó alguna, y si no, se salta.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

SUCCESS = "success"
ERROR = "error"


@dataclass(frozen=True, slots=True)
class Route:
    source: str
    target: str
    kind: str
    condition: str = ""


class Outcome:
    """Cómo terminó un paso, visto desde sus aristas salientes."""

    SUCCEEDED = "succeeded"  # toma las de éxito cuya condición se cumple
    STOPPED = "stopped"  # filtro que no pasó: no toma ninguna
    FAILED = "failed"  # toma las de error cuya condición se cumple
    SKIPPED = "skipped"  # no corrió: no toma ninguna


@dataclass(frozen=True, slots=True)
class Decision:
    target: str
    taken: bool


def decide(
    outgoing: Iterable[Route], outcome: str, condition_holds: Callable[[str], bool]
) -> list[Decision]:
    """Una decisión por arista saliente. `condition_holds` evalúa la condición de la arista;
    solo se llama para las aristas del tipo que corresponde al resultado."""
    wanted = {Outcome.SUCCEEDED: SUCCESS, Outcome.FAILED: ERROR}.get(outcome)
    decisions = []
    for route in outgoing:
        taken = route.kind == wanted and (not route.condition or condition_holds(route.condition))
        decisions.append(Decision(route.target, taken))
    return decisions


def has_error_route(outgoing: Iterable[Route]) -> bool:
    return any(route.kind == ERROR for route in outgoing)


def incoming_counts(keys: Iterable[str], routes: Iterable[Route]) -> dict[str, int]:
    counts = dict.fromkeys(keys, 0)
    for route in routes:
        counts[route.target] += 1
    return counts
