"""Horarios cron: zonas, horario de verano, turnos perdidos y validación."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cauce.triggers.domain.schedules import (
    check_expression,
    check_timezone,
    last_fire,
    next_fire,
    timezones,
    upcoming,
)
from cauce.triggers.domain.triggers import InvalidTriggerError, check_name

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)  # lunes
MEXICO = "America/Mexico_City"
NEW_YORK = "America/New_York"


def test_every_monday_at_nine_in_mexico_city() -> None:
    fires = upcoming("0 9 * * 1", MEXICO, NOW, 2)
    # Ciudad de México es UTC-6 todo el año: las 9:00 son las 15:00 UTC.
    assert fires == [
        datetime(2026, 12, 21, 15, 0, tzinfo=UTC),
        datetime(2026, 12, 28, 15, 0, tzinfo=UTC),
    ]


def test_local_hour_survives_daylight_saving_changes() -> None:
    start = datetime(2026, 3, 6, 0, 0, tzinfo=UTC)
    fires = upcoming("0 9 * * *", NEW_YORK, start, 5)
    assert {fire.astimezone(ZoneInfo(NEW_YORK)).hour for fire in fires} == {9}
    assert {fire.hour for fire in fires} == {13, 14}


def test_hour_skipped_in_spring_fires_right_after_and_repeated_hour_once() -> None:
    spring = upcoming("30 2 * * *", NEW_YORK, datetime(2026, 3, 8, 5, 0, tzinfo=UTC), 1)
    assert spring[0].astimezone(ZoneInfo(NEW_YORK)).strftime("%d %H:%M") == "08 03:00"
    autumn = upcoming("30 1 * * *", NEW_YORK, datetime(2026, 11, 1, 3, 0, tzinfo=UTC), 2)
    assert [f.astimezone(ZoneInfo(NEW_YORK)).day for f in autumn] == [1, 2]


def test_last_fire_includes_the_exact_minute() -> None:
    at = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
    assert last_fire("0 9 * * 1", MEXICO, at) == at
    assert last_fire("0 9 * * 1", MEXICO, at + timedelta(seconds=40)) == at
    assert last_fire("0 9 * * 1", MEXICO, at - timedelta(seconds=1)) == at - timedelta(days=7)


@given(
    minutes=st.integers(0, 2 * 366 * 24 * 60),
    expression=st.sampled_from(["0 9 * * 1", "*/15 * * * *", "30 2 * * *", "30 1 1 * *"]),
    zone=st.sampled_from([MEXICO, NEW_YORK, "UTC", "Asia/Kolkata", "Australia/Lord_Howe"]),
)
def test_last_and_next_surround_now_without_gaps(minutes: int, expression: str, zone: str) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes, seconds=20)
    last, following = last_fire(expression, zone, now), next_fire(expression, zone, now)
    assert last is not None
    assert following is not None
    assert last <= now < following
    assert next_fire(expression, zone, last) == following


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "* * * *",
        "* * * * * *",
        "61 * * * *",
        "0 9 * * lunes",
        "0 0 30 2 *",
        "0 " * 200,
        "@daily",
    ],
)
def test_rejects_bad_expressions(expression: str) -> None:
    with pytest.raises(InvalidTriggerError) as error:
        check_expression(expression, "UTC", NOW, min_minutes=1)
    assert error.value.extra() == {"field": "expression"}


def test_minimum_interval_looks_at_the_shortest_gap() -> None:
    assert check_expression("  0   * * * * ", "UTC", NOW, min_minutes=60) == "0 * * * *"
    for frequent in ("*/30 * * * *", "0,10 9 * * *"):
        with pytest.raises(InvalidTriggerError, match="cada 60 minutos"):
            check_expression(frequent, "UTC", NOW, min_minutes=60)


def test_timezones() -> None:
    assert MEXICO in timezones()
    assert check_timezone("UTC") == "UTC"
    for bad in ("Marte/Olimpo", "", "../../etc/passwd"):
        with pytest.raises(InvalidTriggerError):
            check_timezone(bad)


def test_names() -> None:
    assert check_name("  Reporte   semanal ") == "Reporte semanal"
    for bad in ("   ", "x" * 101):
        with pytest.raises(InvalidTriggerError):
            check_name(bad)
