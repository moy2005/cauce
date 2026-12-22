"""Navegación principal del espacio de trabajo.

Una sección cuya ruta aún no existe se muestra sin enlace («llega en la fase N»). Una que el
rol no permite no se muestra. `shared` no conoce los roles: solo pregunta a
`request.workspace_access.can(acción)`, que pone el decorador de las vistas de espacio.
"""

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.http import HttpRequest
from django.urls import NoReverseMatch, reverse


@dataclass(frozen=True, slots=True)
class NavItem:
    label: str
    icon: str
    url_name: str
    phase: int
    action: str
    # Marca la sección como actual en cualquier pantalla de su módulo (por ejemplo, un flujo).
    whole_namespace: bool = False

    def is_current(self, view_name: str) -> bool:
        if self.whole_namespace:
            return view_name.split(":")[0] == self.url_name.split(":")[0]
        return view_name == self.url_name


@dataclass(frozen=True, slots=True)
class NavGroup:
    title: str
    items: tuple[NavItem, ...]


NAVIGATION = (
    NavGroup(
        "",
        (
            NavItem("Panel", "dashboard", "insights:dashboard", 9, "runs.view"),
            NavItem("Flujos", "flow", "workflows:list", 5, "workflows.view", whole_namespace=True),
            NavItem(
                "Disparadores", "bolt", "triggers:list", 8, "workflows.view", whole_namespace=True
            ),
            NavItem("Ejecuciones", "runs", "engine:runs", 9, "runs.view", whole_namespace=True),
            NavItem("Tablas", "table", "datastore:tables", 6, "tables.view", whole_namespace=True),
        ),
    ),
    NavGroup(
        "Configuración",
        (
            NavItem("Credenciales", "key", "vault:credentials", 4, "credentials.view"),
            NavItem("Miembros", "users", "workspaces:members", 3, "members.view"),
            NavItem("Tokens de API", "token", "workspaces:tokens", 3, "tokens.manage"),
            NavItem("Bitácora", "log", "workspaces:audit", 3, "audit.view"),
            NavItem("Ajustes", "settings", "workspaces:settings", 3, "workspace.rename"),
        ),
    ),
)


def _href(url_name: str, slug: str | None) -> str | None:
    try:
        return reverse(url_name, kwargs={"slug": slug}) if slug else None
    except NoReverseMatch:
        return None


def navigation(request: HttpRequest) -> dict[str, Any]:
    access: Any = getattr(request, "workspace_access", None)
    slug = access.workspace.slug if access else None
    match = getattr(request, "resolver_match", None)
    current = match.view_name if match else ""
    groups = []
    for group in NAVIGATION:
        items = [
            {
                "label": item.label,
                "icon": item.icon,
                "href": _href(item.url_name, slug),
                "current": item.is_current(current),
                "phase": item.phase,
            }
            for item in group.items
            if access is None or access.can(item.action)
        ]
        if items:
            groups.append({"title": group.title, "items": items})
    return {
        "navigation": groups,
        "workspace_access": access,
        "email_enabled": settings.EMAIL_ENABLED,
        "demo_enabled": settings.DEMO_ENABLED,
    }
