"""Navegación principal. Una sección sin ruta todavía se muestra sin enlace."""

from dataclasses import dataclass

from django.http import HttpRequest
from django.urls import NoReverseMatch, reverse


@dataclass(frozen=True, slots=True)
class NavItem:
    label: str
    icon: str
    url_name: str
    phase: int


@dataclass(frozen=True, slots=True)
class NavGroup:
    title: str
    items: tuple[NavItem, ...]


NAVIGATION = (
    NavGroup(
        "",
        (
            NavItem("Panel", "dashboard", "insights:dashboard", 9),
            NavItem("Flujos", "flow", "workflows:list", 5),
            NavItem("Ejecuciones", "runs", "engine:runs", 9),
            NavItem("Tablas", "table", "datastore:tables", 6),
        ),
    ),
    NavGroup(
        "Configuración",
        (
            NavItem("Credenciales", "key", "vault:credentials", 4),
            NavItem("Miembros", "users", "workspaces:members", 3),
            NavItem("Tokens de API", "token", "identity:tokens", 3),
            NavItem("Bitácora", "log", "audit:events", 3),
        ),
    ),
)


def _href(url_name: str) -> str | None:
    try:
        return reverse(url_name)
    except NoReverseMatch:
        return None


def navigation(request: HttpRequest) -> dict[str, object]:
    match = getattr(request, "resolver_match", None)
    current = match.view_name if match else ""
    groups = [
        {
            "title": group.title,
            "items": [
                {
                    "label": item.label,
                    "icon": item.icon,
                    "href": _href(item.url_name),
                    "current": item.url_name == current,
                    "phase": item.phase,
                }
                for item in group.items
            ],
        }
        for group in NAVIGATION
    ]
    return {"navigation": groups}
