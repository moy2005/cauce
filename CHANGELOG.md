# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones con [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Añadido

- Fase 2: sistema de diseño «Plano técnico» con tokens, CSS por capas sin compilación y fuentes IBM Plex alojadas en el proyecto.
- Componentes cotton: botón, campo, lista, casilla, estado, etiqueta, aviso, panel, encabezado de página, estado vacío, diálogo, ícono y logotipo.
- Tabla única de estados (paso, ejecución y flujo) con ícono, texto y color.
- Estructura de la aplicación con barra lateral y menú nativo en pantallas estrechas.
- Catálogo de componentes en `/dev/componentes/` (solo con DEBUG), con grafo de ejemplo y datos extremos.
- Logo final, favicon, iconos de app y manifiesto.
- Pruebas de contraste WCAG AA, de colores solo en tokens y de plantillas sin estilos ni scripts en línea.
- ADR 0009 y DESIGN.md.

## [0.1.0] - 2026-12-20

### Añadido

- Fase 0: plan, producto con historias de usuario y ADR 0001 a 0003.
- Fase 1: proyecto Django 5.2 con módulos y límites verificados por import-linter.
- Configuración por ambiente validada al arrancar; producción rechaza valores inseguros.
- Docker Compose con web, worker, beat, PostgreSQL, Valkey y Mailpit.
- `/health/live` y `/health/ready`, identificador por petición y logs JSON con datos sensibles ocultos.
- Errores de la API en formato Problem Details (RFC 9457).
- CI: Ruff, mypy estricto, import-linter, pruebas con PostgreSQL, gitleaks, pip-audit e imagen de producción.
