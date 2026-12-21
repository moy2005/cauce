"""Datos de la petición que se guardan en la bitácora."""

from django.http import HttpRequest


def client_ip(request: HttpRequest) -> str:
    """IP de quien hace la petición.

    Detrás del proxy de Render, Uvicorn ya pone la IP real en REMOTE_ADDR
    (`--proxy-headers`). No se lee X-Forwarded-For aquí: cualquiera puede falsificarlo.
    """
    return str(request.META.get("REMOTE_ADDR") or "")
