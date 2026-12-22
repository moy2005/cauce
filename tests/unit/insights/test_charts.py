from datetime import date, timedelta

import pytest

from cauce.insights.domain.charts import HEIGHT, LEFT, TOP, WIDTH, DayCount, bar_chart, nice_ceiling


@pytest.mark.parametrize(
    ("value", "top"),
    [(0, 2), (1, 2), (2, 2), (3, 4), (5, 10), (11, 20), (21, 40), (41, 100), (999, 1000)],
)
def test_axis_top_is_round_and_even(value: int, top: int) -> None:
    assert nice_ceiling(value) == top
    assert top % 2 == 0


def days(*counts: tuple[int, int, int]) -> list[DayCount]:
    return [DayCount(date(2026, 12, 1) + timedelta(days=i), *c) for i, c in enumerate(counts)]


def test_segments_stack_without_gaps_and_stay_inside() -> None:
    chart = bar_chart(days((3, 2, 1), (0, 0, 0), (0, 4, 0)))
    first, empty, last = chart.bars
    assert [s.tone for s in first.segments] == ["ok", "fail", "idle"]
    below, above = first.segments[0], first.segments[1]
    assert above.y + above.height == pytest.approx(below.y, abs=0.11)
    assert empty.segments == ()
    assert [s.tone for s in last.segments] == ["fail"]
    for bar in chart.bars:
        assert bar.x >= LEFT
        assert bar.x + bar.width <= WIDTH
        assert all(s.y >= TOP and s.y + s.height <= HEIGHT for s in bar.segments)


def test_a_month_labels_today_and_few_more() -> None:
    chart = bar_chart(days(*[(1, 0, 0)] * 30))
    labelled = [bar for bar in chart.bars if bar.labelled]
    assert chart.bars[-1].labelled
    assert len(labelled) <= 8


def test_no_days_does_not_break() -> None:
    assert bar_chart([]).bars == ()
