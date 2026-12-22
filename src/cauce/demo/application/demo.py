"""Probar Cauce sin registrarse: una cuenta de invitado con su propio espacio y ejemplos.

Cada visita recibe un espacio aparte, así nadie ve ni rompe lo de otra persona. A las 24 horas
se borra todo. Pasa por los mismos casos de uso y límites que una cuenta normal.
"""

from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import transaction

from cauce.engine.api import run_now
from cauce.identity.api import Account, create_guest, delete_guest, expired_guests
from cauce.workflows.api import create_example, publish_workflow, sample_input
from cauce.workspaces.api import create_workspace, delete_owned_workspaces, get_access

LIFETIME = timedelta(hours=24)
WORKSPACE_NAME = "Demostración"
# El último queda listo para que la persona lo ejecute y vea el grafo en vivo. Los otros ya
# corrieron: uno termina bien y otro falla a propósito, para que el panel tenga qué mostrar.
ALREADY_RUN = ("alta-clientes", "fallo-reintento")
TO_TRY = "recorrido"


@transaction.atomic
def open_demo(*, ip: str, now: datetime, is_human: Callable[[], bool]) -> tuple[Account, str]:
    """Devuelve la cuenta y el identificador del espacio."""
    account = create_guest(ip=ip, now=now, lifetime=LIFETIME, is_human=is_human)
    workspace = create_workspace(WORKSPACE_NAME, user_id=account.id, ip=ip, now=now)
    access = get_access(workspace.slug, account.id)
    for key in (*ALREADY_RUN, TO_TRY):
        workflow = create_example(access, key, ip=ip, now=now)
        publish_workflow(access, workflow.id, ip=ip, now=now)
        if key in ALREADY_RUN:
            run_now(access, workflow.id, sample_input(key), ip=ip)
    return account, workspace.slug


def purge_expired(now: datetime) -> int:
    """Por tandas y cada cuenta en su transacción: si una falla, las demás sí se borran."""
    guests = expired_guests(now)
    for user_id in guests:
        with transaction.atomic():
            delete_owned_workspaces(user_id)
            delete_guest(user_id)
    return len(guests)
