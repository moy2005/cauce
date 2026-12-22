"""Pruebas automáticas. Nunca llaman a servicios externos."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "solo-para-pruebas-" + "x" * 40)
# base64 de «cauce-pruebas-automaticas-no-sec»: pública a propósito, producción la rechaza.
os.environ.setdefault("ENCRYPTION_KEYS", "Y2F1Y2UtcHJ1ZWJhcy1hdXRvbWF0aWNhcy1uby1zZWM=")
os.environ.setdefault(
    "DATABASE_URL", "postgres://cauce_migrator:cauce_migrator_local@127.0.0.1:5435/cauce"
)
os.environ["REDIS_URL"] = ""
os.environ["LOG_JSON"] = "true"

from config.settings.base import *  # noqa: F403

ALLOWED_HOSTS = ["testserver", "localhost"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
EMAIL_ENABLED = True
DEMO_ENABLED = True
MAIL_INLINE = True
CELERY_TASK_ALWAYS_EAGER = True
