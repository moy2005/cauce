<p align="center"><img src="logo/cauce-logo.svg" width="88" alt="Logo de Cauce"></p>

<h1 align="center">Cauce</h1>

<p align="center">Automatiza procesos entre servicios con flujos que no se rompen.</p>

Cauce es un orquestador de flujos de trabajo hecho con Django. Cada flujo es un grafo acíclico dirigido (DAG): se dispara por webhook firmado, por horario o a mano; sus pasos corren en paralelo cuando no dependen entre sí, reintentan con espera creciente cuando un servicio externo falla y dejan una traza completa de cada ejecución.

**Estado:** v0.10.0 (endurecimiento) cerrada. Sigue la fase 11, el lanzamiento. Plan completo en [PLAN.md](PLAN.md).

## Arquitectura

```mermaid
flowchart LR
  X[Servicio externo] -->|webhook firmado| E[Cloudflare Worker<br/>buzón en el borde]
  E --> W[Django<br/>web + API]
  U[Navegador<br/>HTML + HTMX] --> W
  W --> P[(PostgreSQL<br/>fuente de verdad)]
  W -->|nodos listos| R[(Redis)] --> C[Workers Celery]
  B[Celery Beat] --> R
  C --> P
  C --> S[APIs externas]
```

PostgreSQL guarda el estado de cada ejecución y cada paso; la cola solo avisa que hay trabajo. Si un worker muere a la mitad, el paso se retoma ([ADR 0002](docs/adr/0002-postgresql-fuente-de-verdad.md)).

## Tecnologías

Python 3.13 · Django 5.2 LTS · Django REST Framework · PostgreSQL 17 · Celery 5 · Valkey (Redis) · HTMX · django-cotton · Docker · GitHub Actions.

## Arrancar en tu equipo

Requisito: Docker Desktop.

```bash
docker compose up --build
```

| Servicio | Dirección |
|---|---|
| Aplicación | http://localhost:8010 |
| Salud | http://localhost:8010/health/ready |
| Catálogo de componentes | http://localhost:8010/dev/componentes/ |
| Correos de prueba (Mailpit) | http://localhost:8026 |
| PostgreSQL | `localhost:5435` |

Pruebas dentro de Docker:

```bash
docker compose --profile test run --rm tests
```

## Desarrollo sin Docker

Requisito: [uv](https://docs.astral.sh/uv/). La base de datos sigue en Docker.

```bash
uv sync
docker compose up -d db
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src config tests
uv run lint-imports
uv run pre-commit install
```

## Pruébalo en dos minutos

1. Crea tu cuenta y un espacio en http://localhost:8010.
2. En *Flujos*, *Nuevo flujo*, elige un ejemplo: ninguno pide credenciales.
3. Presiona *Publicar* y luego *Ejecutar*; los datos de prueba ya vienen escritos.
4. Mira el grafo cambiar en vivo. Toca un paso para ver su entrada, salida, intentos y error.

El ejemplo *Fallo y reintento* falla a propósito: crea la tabla que le falta y usa *Reintentar desde el fallo*.

## Ejecutar un flujo

Un flujo publicado arranca de tres formas, todas desde su página:

- **A mano**, con *Ejecutar* y los datos que escribas.
- **Por webhook**, desde *Disparadores*. La página da la dirección, el secreto y un ejemplo de `curl` ya firmado. Sigue el estándar [Standard Webhooks](https://www.standardwebhooks.com/); también acepta los de GitHub.
- **Por horario**, con una expresión cron y una zona horaria.

También con un comando. `--inline` lo corre en el mismo proceso, sin Celery, y muestra el estado de cada paso:

```bash
docker compose exec web python manage.py run_workflow <id-del-flujo> --input '{"nombre": "Ana"}' --inline
```

Sin `--inline`, los pasos van a los workers. `DISPATCHER=embedded` los corre en hilos del servicio web ([ADR 0007](docs/adr/0007-despachador-embebido.md)).

## Buzón en Cloudflare

En un alojamiento gratuito el servidor duerme. El Worker de `edge/` recibe los webhooks, los guarda y despierta a Cauce solo cuando hace falta ([ADR 0008](docs/adr/0008-buzon-en-cloudflare.md)). En local es opcional; requiere Node 22:

```bash
cd edge
npm ci
npm test
cp .dev.vars.example .dev.vars   # el mismo EDGE_SECRET que Django
npm run migrate:local
npm run dev                      # http://localhost:8787
```

En Django, pon `EDGE_URL=http://localhost:8787` y ese `EDGE_SECRET`.

Límites del plan gratuito: los webhooks y horarios pueden tardar 1 o 2 minutos si el servidor dormía, y el buzón entrega hasta 40 webhooks por minuto.

## Documentación

- [Plan de desarrollo](PLAN.md)
- [Producto: usuarios, glosario e historias](PRODUCT.md)
- [Sistema de diseño](DESIGN.md)
- [Decisiones de arquitectura](docs/adr/README.md)
- [Modelo de amenazas](docs/seguridad/amenazas.md)
- Operación: [respaldo y restauración](docs/operacion/respaldo-y-restauracion.md), [rotar llaves](docs/operacion/rotar-llaves.md), [prueba de carga](docs/operacion/prueba-de-carga.md)
- [Cómo contribuir](CONTRIBUTING.md)
- [Cambios](CHANGELOG.md)
