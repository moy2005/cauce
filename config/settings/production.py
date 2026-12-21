"""Producción. Rechaza arrancar con valores inseguros."""

import base64

from django.core.exceptions import ImproperlyConfigured

from config.settings.base import *  # noqa: F403
from config.settings.base import ALLOWED_HOSTS, ENCRYPTION_KEYS, ENV, SECRET_KEY

INSECURE_MARKERS = ("insecure", "local", "change", "prueba", "dev")
if len(SECRET_KEY) < 50 or any(marker in SECRET_KEY.lower() for marker in INSECURE_MARKERS):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY debe ser aleatoria y de al menos 50 caracteres.")
# Las llaves de desarrollo y pruebas están en el repositorio: decodificadas empiezan con «cauce-».
if any(base64.urlsafe_b64decode(key).startswith(b"cauce-") for key in ENCRYPTION_KEYS):
    raise ImproperlyConfigured(
        "ENCRYPTION_KEYS usa una llave pública de desarrollo. Genera una propia con "
        "`python manage.py generate_encryption_key`."
    )
if ENV.django_debug:
    raise ImproperlyConfigured("DJANGO_DEBUG debe ser false en producción.")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS no puede estar vacío en producción.")

DEBUG = False
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Sin precarga HSTS: obliga a registrar el dominio en la lista de los navegadores, y en un
# subdominio de onrender.com no aplica. Se revisa al tener dominio propio.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
