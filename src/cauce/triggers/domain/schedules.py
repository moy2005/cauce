"""Horarios cron con zona horaria. `cronsim` resuelve el horario de verano como Debian:

una hora que no existe corre en cuanto termina el salto; una que se repite corre una vez.
"""

from datetime import UTC, datetime, timedelta
from functools import cache
from itertools import pairwise
from zoneinfo import ZoneInfo, available_timezones

from cronsim import CronSim, CronSimError

from cauce.triggers.domain.triggers import InvalidTriggerError

MAX_EXPRESSION = 100
_SAMPLES = 60


@cache
def timezones() -> tuple[str, ...]:
    """Zonas con nombre de lugar, más UTC. Las demás son alias viejos."""
    named = (
        z
        for z in available_timezones()
        if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/"))
    )
    return ("UTC", *sorted(named))


def check_timezone(name: str) -> str:
    if name not in timezones():
        raise InvalidTriggerError("timezone", "Elige una zona horaria de la lista.")
    return name


def check_expression(expression: str, timezone: str, now: datetime, *, min_minutes: int) -> str:
    clean = " ".join(expression.split())
    if len(clean) > MAX_EXPRESSION or len(clean.split(" ")) != 5:
        raise InvalidTriggerError(
            "expression",
            "Son cinco campos: minuto, hora, día del mes, mes y día de la semana. "
            "Por ejemplo, 0 9 * * 1.",
        )
    try:
        fires = upcoming(clean, timezone, now, _SAMPLES)
    except CronSimError as problem:
        raise InvalidTriggerError(
            "expression", "No entendemos ese horario. Revisa los cinco campos."
        ) from problem
    if not fires:
        raise InvalidTriggerError("expression", "Ese horario no ocurre nunca.")
    gaps = [later - earlier for earlier, later in pairwise(fires)]
    if gaps and min(gaps) < timedelta(minutes=min_minutes):
        raise InvalidTriggerError(
            "expression", f"Aquí un horario puede repetirse como mucho cada {min_minutes} minutos."
        )
    return clean


def upcoming(expression: str, timezone: str, after: datetime, count: int) -> list[datetime]:
    """Los próximos `count` disparos, en UTC. Menos, si el horario se agota."""
    simulator = CronSim(expression, after.astimezone(ZoneInfo(timezone)))
    found: list[datetime] = []
    for fire in simulator:
        found.append(fire.astimezone(UTC))
        if len(found) == count:
            break
    return found


def next_fire(expression: str, timezone: str, after: datetime) -> datetime | None:
    fires = upcoming(expression, timezone, after, 1)
    return fires[0] if fires else None


def last_fire(expression: str, timezone: str, now: datetime) -> datetime | None:
    """El último disparo que ya tocaba. Tras dormir se recupera solo ese, no todos."""
    just_after = (now + timedelta(minutes=1)).astimezone(ZoneInfo(timezone))
    for fire in CronSim(expression, just_after, reverse=True):
        if fire.astimezone(UTC) <= now:
            return fire.astimezone(UTC)
    return None
