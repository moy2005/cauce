# syntax=docker/dockerfile:1.7
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
RUN useradd --create-home --uid 10001 app
WORKDIR /app

# Para usar Cauce en el equipo: sin las herramientas de desarrollo, que duplican la descarga.
FROM base AS dev
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev && chown -R app:app /app
USER app
CMD ["uvicorn", "config.asgi:application", "--host", "0.0.0.0", "--port", "8000"]

FROM dev AS tests
USER root
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked
USER app
CMD ["pytest"]

FROM base AS production
ENV DJANGO_SETTINGS_MODULE=config.settings.production
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable \
    && DJANGO_SECRET_KEY=build-only DATABASE_URL=postgres://build@localhost/build \
       ENCRYPTION_KEYS=Y2F1Y2UtZGVzYXJyb2xsby1sb2NhbC1uby1zZWNyZXQ= \
       DJANGO_SETTINGS_MODULE=config.settings.local python manage.py collectstatic --noinput \
    && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn config.asgi:application --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers --no-server-header --lifespan off"]
