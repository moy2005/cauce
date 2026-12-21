# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones con [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Añadido

- Fase 0: plan, producto con historias de usuario y ADR 0001 a 0003.
- Fase 1: proyecto Django 5.2 con módulos y límites verificados por import-linter.
- Configuración por ambiente validada al arrancar; producción rechaza valores inseguros.
- Docker Compose con web, worker, beat, PostgreSQL, Valkey y Mailpit.
- `/health/live` y `/health/ready`, identificador por petición y logs JSON con datos sensibles ocultos.
- Errores de la API en formato Problem Details (RFC 9457).
- CI: Ruff, mypy estricto, import-linter, pruebas con PostgreSQL, gitleaks, pip-audit e imagen de producción.
