"""Configuración común a todos los ambientes."""

from pathlib import Path

import dj_database_url
import django_stubs_ext
import structlog

from cauce.shared.infrastructure.encryption import parse_keys
from cauce.shared.infrastructure.logging import mask_sensitive, redact_active_secrets
from config.settings.env import get_env

django_stubs_ext.monkeypatch()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV = get_env()

SECRET_KEY = ENV.django_secret_key.get_secret_value()
ENCRYPTION_KEYS = parse_keys(ENV.encryption_keys.get_secret_value())
DEBUG = ENV.django_debug
ALLOWED_HOSTS = ENV.django_allowed_hosts
CSRF_TRUSTED_ORIGINS = ENV.django_csrf_trusted_origins

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "django_cotton",
    "cauce.shared",
    "cauce.audit",
    "cauce.identity",
    "cauce.workspaces",
    "cauce.vault",
    "cauce.datastore",
    "cauce.workflows",
    "cauce.engine",
    "cauce.triggers",
    "cauce.demo",
]

# Los modelos viven en `infrastructure`; sus migraciones, también.
MIGRATION_MODULES = {
    "audit": "cauce.audit.infrastructure.migrations",
    "identity": "cauce.identity.infrastructure.migrations",
    "workspaces": "cauce.workspaces.infrastructure.migrations",
    "vault": "cauce.vault.infrastructure.migrations",
    "datastore": "cauce.datastore.infrastructure.migrations",
    "workflows": "cauce.workflows.infrastructure.migrations",
    "engine": "cauce.engine.infrastructure.migrations",
    "triggers": "cauce.triggers.infrastructure.migrations",
}

AUTH_USER_MODEL = "identity.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
LOGIN_URL = "identity:login"
LOGIN_REDIRECT_URL = "/espacios/"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "cauce.shared.interface.security.SecurityHeadersMiddleware",
    "cauce.shared.interface.middleware.RequestIdMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "ui" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "cauce.shared.interface.navigation.navigation",
            ],
        },
    },
]

DATABASES = {"default": dj_database_url.parse(ENV.database_url, conn_max_age=60)}
if ENV.database_pool_size:
    # Con ASGI cada petición corre en un hilo nuevo: las conexiones persistentes nunca se
    # reutilizan y se acumulan hasta agotar las de PostgreSQL.
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
        "min_size": 1,
        "max_size": ENV.database_pool_size,
        "timeout": 10,
    }
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DATABASES["default"]["ATOMIC_REQUESTS"] = False
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-mx"
# La base guarda todo en UTC; esta zona solo afecta cómo se muestran las fechas. Cada
# horario cron lleva su propia zona (PLAN.md §4).
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "ui" / "static"]
# Los estáticos son para esta página; WhiteNoise, si no, los ofrece a cualquier otro sitio.
WHITENOISE_ALLOW_ALL_ORIGINS = False
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Correo del sistema (ADR 0010): por API HTTP en Render gratis, por SMTP en local. Sin
# ninguno, se descarta y las pantallas que dependen de él no se ofrecen.
EMAIL_ENABLED = bool(ENV.email_api_service or ENV.email_host)
EMAIL_API_SERVICE = ENV.email_api_service
EMAIL_API_KEY = ENV.email_api_key.get_secret_value()
MAIL_INLINE = False
PASSWORD_RESET_TIMEOUT = 60 * 60
if ENV.email_api_service:
    EMAIL_BACKEND = "cauce.shared.infrastructure.mail.ApiEmailBackend"
elif ENV.email_host:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = ENV.email_host
    EMAIL_PORT = ENV.email_port
    EMAIL_HOST_USER = ENV.email_host_user
    EMAIL_HOST_PASSWORD = ENV.email_host_password.get_secret_value()
    EMAIL_USE_TLS = ENV.email_use_tls
    EMAIL_TIMEOUT = 10
else:
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
DEFAULT_FROM_EMAIL = ENV.default_from_email
SITE_URL = ENV.site_url
# Con qué cambio se publicó; lo muestra /health/live para confirmar un despliegue.
RELEASE = ENV.render_git_commit[:12]

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True  # ningún script la lee: el token va en cada formulario
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "cauce.shared.interface.problems.problem_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.CursorPagination",
    "PAGE_SIZE": 50,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Cauce",
    "DESCRIPTION": "API de Cauce: flujos, ejecuciones y disparadores.",
    "VERSION": "1.0.1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
}

# Celery solo avisa que hay trabajo; el estado vive en PostgreSQL (ADR 0002). Por eso se
# confirma el mensaje al terminar (acks_late) y no se guardan resultados en Redis.
DISPATCHER = ENV.dispatcher
# Buzón de Cloudflare (ADR 0008). Sin él, los webhooks llegan directo a Django.
EDGE_URL = ENV.edge_url
EDGE_SECRET = ENV.edge_secret.get_secret_value()
SCHEDULE_MIN_MINUTES = ENV.schedule_min_minutes
RUNS_PER_DAY = ENV.runs_per_day
DEMO_ENABLED = ENV.demo_enabled
API_REQUESTS_PER_MINUTE = ENV.api_requests_per_minute
CLIENT_IP_HEADER = ENV.client_ip_header
TURNSTILE_SITE_KEY = ENV.turnstile_site_key
TURNSTILE_SECRET_KEY = ENV.turnstile_secret_key.get_secret_value()
CELERY_BROKER_URL = ENV.redis_url or "memory://"
CELERY_RESULT_BACKEND = None
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_TASK_SOFT_TIME_LIMIT = 14 * 60
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TIMEZONE = "UTC"
# El reconciliador recupera pasos de procesos muertos y avisos perdidos (PLAN.md §5).
CELERY_BEAT_SCHEDULE: dict[str, dict[str, object]] = {
    "reconciliar": {"task": "engine.reconcile", "schedule": 60.0},
}

SHARED_PROCESSORS: list[structlog.typing.Processor] = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_logger_name,
    structlog.stdlib.add_log_level,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    mask_sensitive,
    redact_active_secrets,
]
structlog.configure(
    processors=[
        *SHARED_PROCESSORS,
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ],
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "()": structlog.stdlib.ProcessorFormatter,
            "foreign_pre_chain": SHARED_PROCESSORS,
            "processors": [
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.format_exc_info,
                # Otra vez después de formatear la excepción: su texto puede traer un secreto.
                redact_active_secrets,
                structlog.processors.JSONRenderer()
                if ENV.log_json
                else structlog.dev.ConsoleRenderer(colors=False),
            ],
        },
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "structured"}},
    "root": {"handlers": ["console"], "level": ENV.log_level},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
        "uvicorn.access": {"level": "WARNING"},
    },
}
