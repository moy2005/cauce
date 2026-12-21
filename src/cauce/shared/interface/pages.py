"""Páginas generales: portada y catálogo de componentes (solo desarrollo)."""

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from cauce.shared.templatetags.ui import STATUSES


@require_GET
def home(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect("workspaces:list")
    return render(request, "home.html", {"show_catalog": settings.DEBUG})


@require_GET
def catalog(request: HttpRequest) -> HttpResponse:
    """Todos los componentes y sus estados, con datos de ejemplo. Nunca en producción."""
    if not settings.DEBUG:
        raise Http404
    context = {
        "workspace_name": "Operaciones Norte, S.A. de C.V. — espacio con un nombre bastante largo",
        "statuses": list(STATUSES),
        "example_body": '{"email": "{{ trigger.body.email }}"}',
        "plugins": [
            ("http_request", "Petición HTTP"),
            ("slack_message", "Mensaje a Slack"),
            ("send_email", "Correo"),
            ("datastore_insert", "Insertar en tabla"),
        ],
        # Datos extremos a propósito: nombres largos, correos sin espacios, cifras grandes.
        "runs": [
            ("01JFX3K2M8", "Alta de clientes desde el formulario web", "succeeded", "1.2 s", 7),
            ("01JFX3K9QA", "Reporte semanal", "running", "—", 3),
            ("01JFX3KD7T", "Sincronizar pedidos con el ERP", "failed", "48.0 s", 12),
            (
                "01JFX3KH2Z",
                "notificaciones.facturacion.cliente-preferente@empresa-con-dominio-muy-largo.com.mx",
                "retrying",
                "2 min 13 s",
                1_250,
            ),
            ("01JFX3KQ0B", "A", "cancelled", "0.1 s", 0),
        ],
    }
    return render(request, "dev/catalog.html", context)
