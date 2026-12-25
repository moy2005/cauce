"""Navegación del espacio de trabajo: menú lateral y pestañas de «Ajustes del espacio».

Lo que el rol no permite no se muestra. `shared` no conoce los roles: solo pregunta a
`request.workspace_access.can(acción)`, que pone el decorador de las vistas de espacio.
"""

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.http import HttpRequest
from django.urls import reverse


@dataclass(frozen=True, slots=True)
class NavItem:
    label: str
    icon: str
    url_name: str
    action: str = ""  # vacía: la ve cualquiera que pertenezca al espacio
    # Marca la sección como actual en cualquier pantalla de su módulo (por ejemplo, un flujo).
    whole_namespace: bool = False

    def is_current(self, view_name: str) -> bool:
        if self.whole_namespace:
            return view_name.split(":")[0] == self.url_name.split(":")[0]
        return view_name == self.url_name


NAVIGATION = (
    NavItem("Inicio", "dashboard", "insights:dashboard", "runs.view"),
    NavItem("Flujos", "flow", "workflows:list", "workflows.view", whole_namespace=True),
    NavItem("Historial", "runs", "engine:runs", "runs.view", whole_namespace=True),
    NavItem("Arranque automático", "bolt", "triggers:list", "workflows.view", whole_namespace=True),
    NavItem("Tablas", "table", "datastore:tables", "tables.view", whole_namespace=True),
    NavItem(
        "Cuentas conectadas", "key", "vault:credentials", "credentials.view", whole_namespace=True
    ),
)
SETTINGS = (
    NavItem("General", "settings", "workspaces:settings", "workspace.rename"),
    NavItem("Personas", "users", "workspaces:members", "members.view"),
    NavItem("Registro de cambios", "log", "workspaces:audit", "audit.view"),
    NavItem("Tokens de API", "token", "workspaces:tokens", "tokens.manage"),
    NavItem("Tu rol", "user", "workspaces:overview"),
)


def _visible(items: tuple[NavItem, ...], access: Any, view_name: str) -> list[dict[str, Any]]:
    return [
        {
            "label": item.label,
            "icon": item.icon,
            "href": reverse(item.url_name, kwargs={"slug": access.workspace.slug}),
            "current": item.is_current(view_name),
        }
        for item in items
        if not item.action or access.can(item.action)
    ]


def navigation(request: HttpRequest) -> dict[str, Any]:
    access: Any = getattr(request, "workspace_access", None)
    match = getattr(request, "resolver_match", None)
    current = match.view_name if match else ""
    # Las pestañas de un flujo son del flujo, aunque las sirva otro módulo.
    if match and ("workflow_id" in match.kwargs or request.GET.get("flujo")):
        current = "workflows:editor"
    tabs = _visible(SETTINGS, access, current) if access else []
    return {
        "navigation": _visible(NAVIGATION, access, current) if access else [],
        "settings_tabs": tabs,
        "in_settings": any(tab["current"] for tab in tabs),
        "workspace_access": access,
        "email_enabled": settings.EMAIL_ENABLED,
        "demo_enabled": settings.DEMO_ENABLED,
    }
