"""Tareas de Celery comunes."""

from celery import shared_task


@shared_task(name="shared.ping")
def ping() -> str:
    """Comprueba de punta a punta que un worker recibe y ejecuta tareas."""
    return "pong"
