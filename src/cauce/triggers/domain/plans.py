"""Horarios como los diría una persona, y su traducción a cron y de vuelta.

Lo que se guarda es siempre la expresión cron. Una que no encaja en ninguna forma simple se
muestra tal cual, como horario avanzado.
"""

import re
from dataclasses import dataclass

EVERY_HOURS = (1, 2, 3, 4, 6, 8, 12)
# En orden de semana laboral; el número es el de cron, donde 0 es domingo.
WEEK = (
    (1, "lunes"),
    (2, "martes"),
    (3, "miércoles"),
    (4, "jueves"),
    (5, "viernes"),
    (6, "sábado"),
    (0, "domingo"),
)
_DAY_NAMES = dict(WEEK)
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


class PlanError(ValueError):
    def __init__(self, field: str, detail: str) -> None:
        super().__init__(detail)
        self.field = field
        self.detail = detail


class Every:
    HOURS = "hours"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class Plan:
    every: str = Every.WEEK
    hours: str = "1"
    days: tuple[str, ...] = ("1",)
    day: str = "1"
    time: str = "09:00"
    expression: str = ""


def _clock(text: str) -> tuple[int, int]:
    found = _CLOCK.fullmatch(text.strip())
    if not found:
        raise PlanError("time", "Elige una hora, por ejemplo 09:00.")
    return int(found[1]), int(found[2])


def _number(text: str, low: int, high: int) -> int | None:
    if not (text.isascii() and text.isdecimal() and len(text) <= 2):
        return None
    return int(text) if low <= int(text) <= high else None


def to_cron(plan: Plan) -> str:
    if plan.every == Every.CUSTOM:
        return plan.expression
    if plan.every == Every.HOURS:
        hours = _number(plan.hours, 1, 23)
        if hours not in EVERY_HOURS:
            raise PlanError("hours", "Elige cada cuántas horas.")
        return "0 * * * *" if hours == 1 else f"0 */{hours} * * *"
    if plan.every not in {Every.DAY, Every.WEEK, Every.MONTH}:
        raise PlanError("every", "Elige cada cuándo empieza.")
    hour, minute = _clock(plan.time)
    if plan.every == Every.DAY:
        return f"{minute} {hour} * * *"
    if plan.every == Every.MONTH:
        day = _number(plan.day, 1, 31)
        if day is None:
            raise PlanError("day", "Elige un día del 1 al 31.")
        return f"{minute} {hour} {day} * *"
    chosen = {_number(day, 0, 6) for day in plan.days}
    if not chosen or None in chosen:
        raise PlanError("days", "Elige al menos un día.")
    if len(chosen) == len(WEEK):
        return f"{minute} {hour} * * *"
    days = ",".join(str(number) for number in sorted(d for d in chosen if d is not None))
    return f"{minute} {hour} * * {'1-5' if days == '1,2,3,4,5' else days}"


def _weekdays(field: str) -> tuple[str, ...] | None:
    found: set[int] = set()
    for part in field.split(","):
        first, dash, last = part.partition("-")
        low, high = _number(first, 0, 7), _number(last if dash else first, 0, 7)
        if low is None or high is None or low > high:
            return None
        found |= {number % 7 for number in range(low, high + 1)}
    return tuple(str(number) for number, _ in WEEK if number in found)


def from_cron(expression: str) -> Plan:
    custom = Plan(every=Every.CUSTOM, expression=expression)
    fields = expression.split()
    if len(fields) != 5:
        return custom
    minute, hour, day, month, weekday = fields
    if fields[2:] == ["*", "*", "*"] and minute == "0":
        step = "1" if hour == "*" else hour.removeprefix("*/") if hour.startswith("*/") else ""
        if _number(step, 1, 23) in EVERY_HOURS:
            return Plan(every=Every.HOURS, hours=step, expression=expression)
    at, on = _number(hour, 0, 23), _number(minute, 0, 59)
    if at is None or on is None or month != "*":
        return custom
    time = f"{at:02d}:{on:02d}"
    if day == "*" and weekday == "*":
        return Plan(every=Every.DAY, time=time, expression=expression)
    if day == "*" and (days := _weekdays(weekday)):
        return Plan(every=Every.WEEK, days=days, time=time, expression=expression)
    if weekday == "*" and (number := _number(day, 1, 31)) is not None:
        return Plan(every=Every.MONTH, day=str(number), time=time, expression=expression)
    return custom


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} y {words[-1]}"


def describe(expression: str) -> str:
    """«0 9 * * 1» → «Cada lunes a las 9:00»."""
    plan = from_cron(expression)
    if plan.every == Every.CUSTOM:
        return f"Horario avanzado: {expression}"
    if plan.every == Every.HOURS:
        return "Cada hora" if plan.hours == "1" else f"Cada {plan.hours} horas"
    hour, minute = _clock(plan.time)
    clock = f"{'a la' if hour == 1 else 'a las'} {hour}:{minute:02d}"
    if plan.every == Every.DAY or len(plan.days) == len(WEEK):
        return f"Todos los días {clock}"
    if plan.every == Every.MONTH:
        return f"El día {plan.day} de cada mes {clock}"
    if plan.days == ("1", "2", "3", "4", "5"):
        return f"De lunes a viernes {clock}"
    return f"Cada {_join([_DAY_NAMES[int(day)] for day in plan.days])} {clock}"
