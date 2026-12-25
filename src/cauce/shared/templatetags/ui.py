"""Etiquetas de plantilla del sistema de diseño."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django import template

from cauce.shared.domain.names import step_name

register = template.Library()
register.filter("step_name", step_name)


@dataclass(frozen=True, slots=True)
class StatusMeta:
    tone: str  # ok, run, fail, idle, info: clase CSS y color
    icon: str
    label: str
    spinning: bool = False


# Única tabla de estados visibles. El color nunca va solo: cada estado lleva ícono y texto.
STATUSES: dict[str, StatusMeta] = {
    # Pasos y ejecuciones
    "pending": StatusMeta("idle", "clock", "Pendiente"),
    "queued": StatusMeta("idle", "clock", "En cola"),
    "running": StatusMeta("run", "loader", "En curso", spinning=True),
    "retrying": StatusMeta("run", "retry", "Reintentando"),
    "waiting": StatusMeta("run", "clock", "En espera"),
    "succeeded": StatusMeta("ok", "check", "Completado"),
    "failed": StatusMeta("fail", "error", "Falló"),
    "timed_out": StatusMeta("fail", "clock", "Tiempo agotado"),
    "skipped": StatusMeta("idle", "skip", "Saltado"),
    "cancelled": StatusMeta("idle", "cancel", "Cancelado"),
    # Flujos
    "draft": StatusMeta("info", "edit", "Borrador"),
    "active": StatusMeta("ok", "check", "Activo"),
    "paused": StatusMeta("idle", "pause", "En pausa"),
    "archived": StatusMeta("idle", "archive", "Archivado"),
    # Disparadores
    "enabled": StatusMeta("ok", "check", "Activo"),
    "disabled": StatusMeta("idle", "pause", "Desactivado"),
}
UNKNOWN = StatusMeta("idle", "info", "Desconocido")


@register.simple_tag
def status_meta(state: str) -> StatusMeta:
    return STATUSES.get(state, UNKNOWN)


@register.filter
def readable(problem: Any) -> str:
    """El mensaje de un problema del flujo, con los nombres de sus pasos y no sus claves."""
    text = str(problem.message)
    for key in problem.nodes:
        text = text.replace(f"«{key}»", f"«{step_name(key)}»")
    return text


@register.filter
def duration(value: timedelta | float | None) -> str:
    """Tiempo corto y legible: «0.4 s», «12 s», «3 min 5 s», «1 h 2 min». Un número son ms."""
    if value is None or value == "":
        return "—"
    seconds = value.total_seconds() if isinstance(value, timedelta) else float(value) / 1000
    if seconds < 1:
        return f"{round(seconds * 1000)} ms"
    if seconds < 10:
        return f"{seconds:.1f} s"
    whole = round(seconds)
    if whole < 60:
        return f"{whole} s"
    if whole < 3600:
        return f"{whole // 60} min {whole % 60} s"
    return f"{whole // 3600} h {whole % 3600 // 60} min"
