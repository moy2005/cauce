"""Raíz de composición: une los casos de uso con sus implementaciones."""

from django.conf import settings

from cauce.identity.infrastructure import turnstile
from cauce.identity.infrastructure.gateways import DjangoAccounts, DjangoSecondFactors

accounts = DjangoAccounts()
second_factors = DjangoSecondFactors()


def is_human(token: str, ip: str) -> bool:
    """Sin llaves de Turnstile (local y pruebas) no hay casilla: solo queda el límite por IP."""
    if not settings.TURNSTILE_SECRET_KEY:
        return True
    return turnstile.is_human(settings.TURNSTILE_SECRET_KEY, token, ip)
