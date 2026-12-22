"""Estados de una ejecución y de cada paso, con sus transiciones válidas (PLAN.md §5).

Las transiciones viven en un solo lugar: una no permitida lanza `InvalidTransitionError`.
"""

from cauce.shared.domain.errors import ConflictError


class RunStatus:
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"

    ALL = (QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED, TIMED_OUT)
    ACTIVE = (QUEUED, RUNNING)
    FINISHED = (SUCCEEDED, FAILED, CANCELLED, TIMED_OUT)
    RETRYABLE = (FAILED, CANCELLED, TIMED_OUT)


class StepStatus:
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    WAITING = "waiting"  # «Esperar»: agendado, sin ocupar un hilo
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"

    ALL = (PENDING, QUEUED, RUNNING, RETRYING, WAITING, SUCCEEDED, FAILED, SKIPPED, CANCELLED)
    OPEN = (PENDING, QUEUED, RUNNING, RETRYING, WAITING)
    FINISHED = (SUCCEEDED, FAILED, SKIPPED, CANCELLED)


RUN_TRANSITIONS: dict[str, frozenset[str]] = {
    RunStatus.QUEUED: frozenset({RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.TIMED_OUT}),
    RunStatus.RUNNING: frozenset(
        {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.TIMED_OUT}
    ),
}

STEP_TRANSITIONS: dict[str, frozenset[str]] = {
    StepStatus.PENDING: frozenset(
        {StepStatus.QUEUED, StepStatus.SKIPPED, StepStatus.CANCELLED, StepStatus.SUCCEEDED}
    ),
    StepStatus.QUEUED: frozenset({StepStatus.RUNNING, StepStatus.CANCELLED}),
    StepStatus.RUNNING: frozenset(
        {
            StepStatus.SUCCEEDED,
            StepStatus.FAILED,
            StepStatus.RETRYING,
            StepStatus.WAITING,
            StepStatus.CANCELLED,
        }
    ),
    StepStatus.WAITING: frozenset({StepStatus.SUCCEEDED, StepStatus.FAILED, StepStatus.CANCELLED}),
    StepStatus.RETRYING: frozenset({StepStatus.QUEUED, StepStatus.FAILED, StepStatus.CANCELLED}),
}


class InvalidTransitionError(ConflictError):
    code = "invalid_transition"
    title = "Ese cambio de estado no está permitido."


def sources_of(transitions: dict[str, frozenset[str]], target: str) -> tuple[str, ...]:
    """Estados desde los que se puede llegar a `target`: la condición del `UPDATE … WHERE`."""
    return tuple(sorted(s for s, targets in transitions.items() if target in targets))


def check(transitions: dict[str, frozenset[str]], current: str, target: str) -> None:
    if target not in transitions.get(current, frozenset()):
        raise InvalidTransitionError(f"No se puede pasar de «{current}» a «{target}».")
