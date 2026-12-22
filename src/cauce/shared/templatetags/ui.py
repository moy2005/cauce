"""Etiquetas de plantilla del sistema de diseño."""

from dataclasses import dataclass

from django import template

register = template.Library()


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
