"""Geometría de la gráfica de ejecuciones por día: barras apiladas, SVG en el servidor."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

WIDTH = 720
HEIGHT = 160
LEFT = 36  # números del eje
BOTTOM = 22  # fechas
TOP = 10
MAX_BAR = 40
MAX_LABELS = 8


@dataclass(frozen=True, slots=True)
class DayCount:
    day: date
    succeeded: int
    failed: int
    cancelled: int

    @property
    def total(self) -> int:
        return self.succeeded + self.failed + self.cancelled


@dataclass(frozen=True, slots=True)
class Segment:
    tone: str
    y: float
    height: float


@dataclass(frozen=True, slots=True)
class Bar:
    count: DayCount
    x: float
    width: float
    center: float
    segments: tuple[Segment, ...]
    labelled: bool


@dataclass(frozen=True, slots=True)
class Tick:
    value: int
    y: float


@dataclass(frozen=True, slots=True)
class Chart:
    bars: tuple[Bar, ...]
    ticks: tuple[Tick, ...]
    left: int = LEFT
    width: int = WIDTH
    height: int = HEIGHT


def nice_ceiling(value: int) -> int:
    """El tope del eje: 2, 4, 10, 20, 40, 100… siempre par, para que la mitad sea entera."""
    scale = 1
    while True:
        for step in (2, 4, 10):
            if value <= step * scale:
                return step * scale
        scale *= 10


def bar_chart(counts: Sequence[DayCount]) -> Chart:
    top = nice_ceiling(max((count.total for count in counts), default=0))
    floor = HEIGHT - BOTTOM
    unit = (floor - TOP) / top
    slot = (WIDTH - LEFT) / max(len(counts), 1)
    width = min(MAX_BAR, slot * 0.7)
    every = max(1, -(-len(counts) // MAX_LABELS))
    bars = []
    for index, count in enumerate(counts):
        center = LEFT + slot * (index + 0.5)
        segments = []
        y = float(floor)
        for tone, amount in (
            ("ok", count.succeeded),
            ("fail", count.failed),
            ("idle", count.cancelled),
        ):
            if amount:
                y -= amount * unit
                segments.append(Segment(tone, round(y, 1), round(amount * unit, 1)))
        # Se cuenta desde el final: la fecha de hoy siempre lleva etiqueta.
        labelled = (len(counts) - 1 - index) % every == 0
        bars.append(
            Bar(
                count,
                round(center - width / 2, 1),
                round(width, 1),
                round(center, 1),
                tuple(segments),
                labelled,
            )
        )
    ticks = tuple(Tick(value, round(floor - value * unit, 1)) for value in (0, top // 2, top))
    return Chart(tuple(bars), ticks)
