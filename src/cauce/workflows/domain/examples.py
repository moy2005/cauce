"""Flujos de ejemplo que se cargan con un clic. Ninguno necesita credenciales.

Cada uno enseña algo distinto del motor. Una prueba los publica y los ejecuta todos.
"""

from dataclasses import dataclass
from typing import Any

from cauce.plugins.api import TRIGGER
from cauce.workflows.domain.definition import Definition, EdgeSpec, NodeSpec


@dataclass(frozen=True, slots=True)
class Example:
    key: str
    name: str
    description: str
    definition: Definition
    tables: tuple[str, ...] = ()


def _start(sample: dict[str, Any]) -> NodeSpec:
    return NodeSpec("inicio", TRIGGER, {"sample": sample}, retry_max=0)


_TOUR = Example(
    key="recorrido",
    name="Recorrido en vivo",
    description="Un pedido grande espera 5 segundos de revisión; uno chico se aprueba al momento. "
    "Sirve para ver el grafo cambiar de color: un camino corre y el otro se salta.",
    definition=Definition(
        nodes=(
            _start({"body": {"cliente": "Ana", "total": 120}}),
            NodeSpec("es_grande", "condition", {"value": "{{ trigger.body.total > 100 }}"}),
            NodeSpec("revisar", "wait", {"seconds": 5}),
            NodeSpec(
                "aprobar",
                "transform",
                {"output": {"texto": "Pedido de {{ trigger.body.cliente }} aprobado"}},
            ),
            NodeSpec(
                "resumen",
                "transform",
                {
                    "output": {
                        "cliente": "{{ trigger.body.cliente }}",
                        "revisado": "{{ nodes.es_grande.output.result }}",
                    }
                },
            ),
        ),
        edges=(
            EdgeSpec("inicio", "es_grande"),
            EdgeSpec("es_grande", "revisar", condition="nodes.es_grande.output.result"),
            EdgeSpec("es_grande", "aprobar", condition="not nodes.es_grande.output.result"),
            EdgeSpec("revisar", "resumen"),
            EdgeSpec("aprobar", "resumen"),
        ),
    ),
)

_SIGNUP = Example(
    key="alta-clientes",
    name="Alta de clientes",
    description="Recibe un cliente, descarta los que no traen correo y guarda una fila. Agrégale "
    "un webhook para recibirlos desde un formulario.",
    tables=("clientes",),
    definition=Definition(
        nodes=(
            _start({"body": {"nombre": "Ana López", "correo": "ana@ejemplo.com"}}),
            NodeSpec("con_correo", "filter", {"value": "{{ '@' in trigger.body.correo }}"}),
            NodeSpec(
                "guardar",
                "datastore_insert",
                {
                    "table": "clientes",
                    "values": {
                        "nombre": "{{ trigger.body.nombre | trim }}",
                        "correo": "{{ trigger.body.correo | lower }}",
                    },
                },
            ),
            NodeSpec(
                "bienvenida",
                "transform",
                {"output": {"texto": "Hola, {{ trigger.body.nombre | trim }}. Ya estás dentro."}},
            ),
        ),
        edges=(
            EdgeSpec("inicio", "con_correo"),
            EdgeSpec("con_correo", "guardar"),
            EdgeSpec("guardar", "bienvenida"),
        ),
    ),
)

_MONITOR = Example(
    key="vigilar-sitio",
    name="Vigilar un sitio web",
    description="Pide una página y, si falla tras dos reintentos, anota el incidente en una tabla. "
    "Agrégale un horario para revisarla sola.",
    tables=("incidentes",),
    definition=Definition(
        nodes=(
            _start({"body": {"url": "https://example.com"}}),
            NodeSpec(
                "consultar",
                "http_request",
                {"method": "GET", "url": "{{ trigger.body.url }}"},
                retry_max=2,
                timeout_s=15,
            ),
            NodeSpec(
                "todo_bien",
                "transform",
                {"output": {"estado": "{{ nodes.consultar.output.status }}"}},
            ),
            NodeSpec(
                "anotar_incidente",
                "datastore_insert",
                {
                    "table": "incidentes",
                    "values": {
                        "url": "{{ trigger.body.url }}",
                        "error": "{{ nodes.consultar.error.message }}",
                    },
                },
            ),
        ),
        edges=(
            EdgeSpec("inicio", "consultar"),
            EdgeSpec("consultar", "todo_bien"),
            EdgeSpec("consultar", "anotar_incidente", kind="error"),
        ),
    ),
)

_COMPARE = Example(
    key="comparar-repositorios",
    name="Comparar dos repositorios",
    description="Consulta dos repositorios de GitHub al mismo tiempo y junta el resultado. Enseña "
    "el paralelismo: el último paso espera a los dos.",
    definition=Definition(
        nodes=(
            _start({"body": {"uno": "django/django", "dos": "pallets/flask"}}),
            NodeSpec(
                "repo_uno",
                "http_request",
                {"method": "GET", "url": "https://api.github.com/repos/{{ trigger.body.uno }}"},
            ),
            NodeSpec(
                "repo_dos",
                "http_request",
                {"method": "GET", "url": "https://api.github.com/repos/{{ trigger.body.dos }}"},
            ),
            NodeSpec(
                "comparar",
                "transform",
                {
                    "output": {
                        "estrellas_uno": "{{ nodes.repo_uno.output.body.stargazers_count }}",
                        "estrellas_dos": "{{ nodes.repo_dos.output.body.stargazers_count }}",
                        "gana": "{{ trigger.body.uno if nodes.repo_uno.output.body.stargazers_count"
                        " >= nodes.repo_dos.output.body.stargazers_count else trigger.body.dos }}",
                    }
                },
            ),
        ),
        edges=(
            EdgeSpec("inicio", "repo_uno"),
            EdgeSpec("inicio", "repo_dos"),
            EdgeSpec("repo_uno", "comparar"),
            EdgeSpec("repo_dos", "comparar"),
        ),
    ),
)

_RETRY = Example(
    key="fallo-reintento",
    name="Fallo y reintento",
    description="Falla a propósito: guarda en la tabla pedidos_demo, que no existe. Créala en "
    "Tablas y usa «Reintentar desde el fallo»: los pasos anteriores no se repiten.",
    definition=Definition(
        nodes=(
            _start({"body": {"producto": "Café", "piezas": 3, "precio": 85}}),
            NodeSpec(
                "calcular",
                "transform",
                {"output": {"total": "{{ trigger.body.piezas * trigger.body.precio }}"}},
            ),
            NodeSpec(
                "guardar_pedido",
                "datastore_insert",
                {
                    "table": "pedidos_demo",
                    "values": {
                        "producto": "{{ trigger.body.producto }}",
                        "total": "{{ nodes.calcular.output.total }}",
                    },
                },
            ),
            NodeSpec(
                "confirmar",
                "transform",
                {"output": {"texto": "Pedido de {{ trigger.body.producto }} guardado"}},
            ),
        ),
        edges=(
            EdgeSpec("inicio", "calcular"),
            EdgeSpec("calcular", "guardar_pedido"),
            EdgeSpec("guardar_pedido", "confirmar"),
        ),
    ),
)

EXAMPLES: dict[str, Example] = {
    example.key: example for example in (_TOUR, _SIGNUP, _MONITOR, _COMPARE, _RETRY)
}
