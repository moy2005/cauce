"""Horarios en palabras: ida y vuelta con cron."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cauce.triggers.domain.plans import EVERY_HOURS, Plan, PlanError, describe, from_cron, to_cron


@pytest.mark.parametrize(
    ("expression", "text"),
    [
        ("0 9 * * 1", "Cada lunes a las 9:00"),
        ("30 8 * * 1-5", "De lunes a viernes a las 8:30"),
        ("0 13 * * 0,3,6", "Cada miércoles, sábado y domingo a las 13:00"),
        ("0 9 * * 7", "Cada domingo a las 9:00"),
        ("0 9 * * 0-6", "Todos los días a las 9:00"),
        ("5 1 * * *", "Todos los días a la 1:05"),
        ("0 * * * *", "Cada hora"),
        ("0 */6 * * *", "Cada 6 horas"),
        ("0 7 1 * *", "El día 1 de cada mes a las 7:00"),
        ("*/15 * * * *", "Horario avanzado: */15 * * * *"),
        ("0 */5 * * *", "Horario avanzado: 0 */5 * * *"),
        ("0 9 1 * 1", "Horario avanzado: 0 9 1 * 1"),
        ("0 9 * 6 *", "Horario avanzado: 0 9 * 6 *"),
        ("0 9 * * MON", "Horario avanzado: 0 9 * * MON"),
        ("0 9 * * 5-1", "Horario avanzado: 0 9 * * 5-1"),
        ("nada", "Horario avanzado: nada"),
    ],
)
def test_describes_a_schedule_in_words(expression: str, text: str) -> None:
    assert describe(expression) == text


clock = st.tuples(st.integers(0, 23), st.integers(0, 59)).map(lambda t: f"{t[0]:02d}:{t[1]:02d}")
plans = st.one_of(
    st.builds(Plan, every=st.just("hours"), hours=st.sampled_from([str(h) for h in EVERY_HOURS])),
    st.builds(Plan, every=st.just("day"), time=clock),
    st.builds(
        Plan,
        every=st.just("week"),
        time=clock,
        days=st.sets(st.sampled_from("0123456"), min_size=1, max_size=6).map(tuple),
    ),
    st.builds(Plan, every=st.just("month"), time=clock, day=st.integers(1, 31).map(str)),
)


@given(plans)
def test_round_trip(plan: Plan) -> None:
    found = from_cron(to_cron(plan))
    assert found.every == plan.every
    assert to_cron(found) == to_cron(plan)
    if plan.every == "week":
        assert set(found.days) == set(plan.days)


@pytest.mark.parametrize(
    ("plan", "field"),
    [
        (Plan(every="nunca"), "every"),
        (Plan(every="hours", hours="5"), "hours"),
        (Plan(every="day", time="25:00"), "time"),
        (Plan(every="day", time=""), "time"),
        (Plan(every="week", days=()), "days"),
        (Plan(every="week", days=("9",)), "days"),
        (Plan(every="month", day="32"), "day"),
        (Plan(every="month", day="x"), "day"),
    ],
)
def test_says_what_is_missing(plan: Plan, field: str) -> None:
    with pytest.raises(PlanError) as problem:
        to_cron(plan)
    assert problem.value.field == field


def test_every_day_of_the_week_is_every_day() -> None:
    assert to_cron(Plan(every="week", days=tuple("0123456"), time="09:00")) == "0 9 * * *"
