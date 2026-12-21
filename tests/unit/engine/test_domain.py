"""Estados, reintentos y aristas: Python puro."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cauce.engine.domain.retry import CAP_S, backoff, can_retry
from cauce.engine.domain.routing import Outcome, Route, decide, has_error_route, incoming_counts
from cauce.engine.domain.states import (
    RUN_TRANSITIONS,
    STEP_TRANSITIONS,
    InvalidTransitionError,
    RunStatus,
    StepStatus,
    check,
    sources_of,
)


class TestStates:
    def test_finished_states_have_no_way_out(self) -> None:
        for status in StepStatus.FINISHED:
            if status == StepStatus.SUCCEEDED:
                continue
            assert status not in STEP_TRANSITIONS
        assert not set(RunStatus.FINISHED) & set(RUN_TRANSITIONS)

    def test_sources_and_check(self) -> None:
        assert sources_of(STEP_TRANSITIONS, StepStatus.RUNNING) == (StepStatus.QUEUED,)
        assert set(sources_of(STEP_TRANSITIONS, StepStatus.CANCELLED)) == set(StepStatus.OPEN)
        check(STEP_TRANSITIONS, StepStatus.RUNNING, StepStatus.RETRYING)
        with pytest.raises(InvalidTransitionError):
            check(STEP_TRANSITIONS, StepStatus.PENDING, StepStatus.RUNNING)
        with pytest.raises(InvalidTransitionError):
            check(RUN_TRANSITIONS, RunStatus.SUCCEEDED, RunStatus.RUNNING)


class TestRetry:
    @given(st.integers(1, 30), st.floats(0, 1))
    def test_full_jitter_stays_under_the_cap(self, attempt: int, chance: float) -> None:
        wait = backoff(attempt, random=lambda: chance)
        assert 0 <= wait <= min(CAP_S, 5 * 2 ** (attempt - 1))

    def test_retry_after_wins_with_a_limit(self) -> None:
        assert backoff(1, random=lambda: 0.0, retry_after=12) == 12
        assert backoff(1, random=lambda: 0.0, retry_after=99_999) == 3600

    def test_retry_max_counts_retries(self) -> None:
        assert [can_retry(n, 3) for n in (1, 3, 4)] == [True, True, False]
        assert can_retry(1, 0) is False


class TestRouting:
    ROUTES = (
        Route("a", "b", "success"),
        Route("a", "c", "success", "x"),
        Route("a", "d", "error"),
    )

    def taken(self, outcome: str, holds: bool = True) -> dict[str, bool]:
        return {d.target: d.taken for d in decide(self.ROUTES, outcome, lambda _c: holds)}

    def test_success_takes_success_edges_whose_condition_holds(self) -> None:
        assert self.taken(Outcome.SUCCEEDED) == {"b": True, "c": True, "d": False}
        assert self.taken(Outcome.SUCCEEDED, holds=False) == {"b": True, "c": False, "d": False}

    def test_failure_takes_error_edges(self) -> None:
        assert self.taken(Outcome.FAILED) == {"b": False, "c": False, "d": True}

    @pytest.mark.parametrize("outcome", [Outcome.STOPPED, Outcome.SKIPPED])
    def test_stopped_and_skipped_take_nothing(self, outcome: str) -> None:
        assert not any(self.taken(outcome).values())

    def test_helpers(self) -> None:
        assert has_error_route(self.ROUTES)
        assert not has_error_route(self.ROUTES[:2])
        assert incoming_counts("abcd", self.ROUTES) == {"a": 0, "b": 1, "c": 1, "d": 1}
