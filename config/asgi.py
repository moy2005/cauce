import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
os.environ.setdefault("DATABASE_POOL_SIZE", "10")

application = get_asgi_application()

# Aquí y no en `AppConfig.ready`: solo el servidor web lo necesita, no cada comando.
from cauce.engine.api import start_background  # noqa: E402 - exige Django ya configurado

start_background()
