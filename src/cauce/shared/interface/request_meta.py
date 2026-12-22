"""Datos de la petición que se guardan en la bitácora."""

import ipaddress

from django.conf import settings
from django.http import HttpRequest


def client_ip(request: HttpRequest) -> str:
    """IP de quien hace la petición.

    Detrás de un proxy, la conexión es del proxy; la IP real viene en la cabecera que él
    escribe siempre (`CLIENT_IP_HEADER`). No se lee X-Forwarded-For: quien visita puede
    ponerle lo que quiera y así saltarse los límites por IP o ensuciar la bitácora.
    """
    if settings.CLIENT_IP_HEADER:
        found = _valid(request.headers.get(settings.CLIENT_IP_HEADER, ""))
        if found:
            return found
    return _valid(str(request.META.get("REMOTE_ADDR") or ""))


def _valid(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return ""
