"""Pruebas automáticas. Nunca llaman a servicios externos."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "solo-para-pruebas-" + "x" * 40)
os.environ.setdefault(
    "DATABASE_URL", "postgres://cauce_migrator:cauce_migrator_local@localhost:5435/cauce"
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
CELERY_TASK_ALWAYS_EAGER = True
