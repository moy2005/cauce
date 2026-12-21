import time
import uuid

from hypothesis import given
from hypothesis import strategies as st

from cauce.shared.domain.ids import uuid7, uuid7_timestamp_ms


def test_uuid7_has_version_and_variant() -> None:
    value = uuid7()
    assert value.version == 7
    assert value.variant == uuid.RFC_4122


def test_uuid7_embeds_current_time() -> None:
    before = time.time_ns() // 1_000_000
    value = uuid7()
    after = time.time_ns() // 1_000_000
    assert before <= uuid7_timestamp_ms(value) <= after


def test_uuid7_sorts_by_creation_time() -> None:
    first = uuid7()
    time.sleep(0.002)
    second = uuid7()
    assert first < second


@given(st.integers(min_value=2, max_value=50))
def test_uuid7_values_are_unique(count: int) -> None:
    assert len({uuid7() for _ in range(count)}) == count
