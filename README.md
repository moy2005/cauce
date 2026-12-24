<p align="center"><img src="logo/cauce-logo.svg" width="88" alt="Logo de Cauce"></p>

<h1 align="center">Cauce</h1>

<p align="center">Automatiza procesos entre servicios con flujos que no se rompen.</p>

<p align="center">
  <a href="https://github.com/moy2005/cauce/actions/workflows/ci.yml"><img src="https://github.com/moy2005/cauce/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/moy2005/cauce/actions/workflows/nocturno.yml"><img src="https://github.com/moy2005/cauce/actions/workflows/nocturno.yml/badge.svg?branch=main" alt="Pruebas nocturnas"></a>
</p>

<p align="center"><img src="docs/media/cauce.gif" width="860" alt="Un flujo corriendo en vivo: los pasos cambian de color, una rama se ejecuta y la otra se salta"></p>

<p align="center"><a href="https://cauce-beqh.onrender.com/demo/"><b>Pruébalo en línea</b></a> · <a href="docs/media/cauce.mp4">Video de 90 segundos</a></p>

Cuando llega un formulario hay que validarlo, guardarlo y avisar. Un script lo resuelve hasta que un servicio falla a la mitad y nadie sabe qué se hizo y qué no. En Cauce ese proceso es un grafo de pasos: corren en orden o en paralelo, reintentan solos y, si algo falla, se ve en qué paso fue y se retoma desde ahí.

## Pruébalo

**En línea, sin cuenta:** abre [cauce-beqh.onrender.com/demo](https://cauce-beqh.onrender.com/demo/). Es un plan gratuito: si nadie lo ha usado en 15 minutos, la primera página tarda cerca de un minuto. Tu espacio se borra a las 24 horas.

**En tu equipo**, con Docker Desktop:

```bash
git clone https://github.com/moy2005/cauce.git
cd cauce
docker compose up --build
```

La primera vez descarga unos 250 MB: con una conexión de 16 Mbps o más, está listo en unos 5 minutos. Después arranca en medio minuto.

Abre http://localhost:8010 y presiona **Probar sin cuenta**.

En los dos casos tendrás un espacio con tres flujos: uno terminó bien, otro falló a propósito y el tercero espera a que lo ejecutes.

## Qué hace

- **Se dispara** por webhook firmado ([Standard Webhooks](https://www.standardwebhooks.com/) y GitHub), por horario con zona horaria, a mano o por API.
- **Conecta** HTTP, Slack, Discord, Telegram, correo, GitHub y tablas propias, con condiciones, filtros y esperas.
- **Resiste fallos:** reintentos con espera creciente, ramas de error, reintento desde el paso que falló, y ningún paso se pierde si un proceso muere a la mitad.
- **Se deja ver:** grafo en vivo, entrada y salida de cada paso, métricas y bitácora que no se puede alterar.
- **Para equipos:** espacios separados, cuatro roles, invitaciones, tokens de API y verificación en dos pasos.
- **Cuida los secretos:** cifrados con llaves rotables, y tapados en salidas, errores y registros.

## Cómo está hecho

```mermaid
flowchart LR
  X[Servicio externo] -->|webhook firmado| E[Cloudflare Worker<br/>buzón en D1]
  E -->|entrega y despierta| W[Django<br/>web + API]
  U[Navegador<br/>HTML + HTMX] --> W
  W <--> P[(PostgreSQL<br/>fuente de verdad)]
  W -->|pasos listos| R[(Valkey)] --> C[Workers Celery]
  B[Celery Beat] --> R
  C <--> P
  C --> S[APIs externas]
```

PostgreSQL guarda el estado de cada ejecución; la cola solo avisa que hay trabajo. En línea, sobre planes gratuitos, los pasos corren en hilos del servicio web en lugar de Celery: es un cambio de configuración, no de código.

Es un monolito modular en Python 3.13 y Django 5.2, sin Node en la interfaz. Las decisiones que más pesan:

| Decisión | Por qué |
|---|---|
| [PostgreSQL como fuente de verdad](docs/adr/0002-postgresql-fuente-de-verdad.md) | Si la cola se pierde, el trabajo no |
| [Planificar por pasos listos](docs/adr/0003-planificacion-por-nodos-listos.md) | Ramas, errores y reintentos parciales sin `chord` |
| [Versiones inmutables](docs/adr/0004-versiones-inmutables.md) | Editar un flujo no altera lo que está corriendo |
| [Plantillas en sandbox y salidas solo a internet](docs/adr/0006-sandbox-jinja2-y-destinos-seguros.md) | Quien arma un flujo no puede leer el servidor ni su red |
| [Buzón en Cloudflare](docs/adr/0008-buzon-en-cloudflare.md) | El servidor gratuito duerme; los webhooks no se pierden |

[Las 13 decisiones](docs/adr/README.md) · [Modelo de amenazas](docs/seguridad/amenazas.md) · [Plan y fases](PLAN.md)

## Calidad

- Más de 1,200 pruebas contra PostgreSQL real, 97 % de cobertura, tipos estrictos y límites entre módulos verificados en cada cambio.
- [Prueba de carga](docs/operacion/prueba-de-carga.md): 50 ejecuciones de 10 pasos a la vez en 9.1 s; aceptar un webhook toma 89 ms (p95).
- Cada noche: carga, restauración de un respaldo y escaneo activo con OWASP ZAP, con sesión y sin ella.

## Usarlo

Un flujo también se ejecuta con un comando. `--inline` lo corre sin Celery y muestra cada paso:

```bash
docker compose exec web python manage.py run_workflow <id-del-flujo> --input '{"nombre": "Ana"}' --inline
```

| Servicio local | Dirección |
|---|---|
| Aplicación | http://localhost:8010 |
| Correos de prueba (Mailpit) | http://localhost:8026 |
| Salud | http://localhost:8010/health/ready |
| Componentes de la interfaz | http://localhost:8010/dev/componentes/ |

## Desarrollo

Requisito: [uv](https://docs.astral.sh/uv/). La base sigue en Docker.

```bash
uv sync
docker compose up -d db
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src config tests
uv run lint-imports
```

El Worker de `edge/` es opcional en local y requiere Node 22:

```bash
cd edge && npm ci && npm test
cp .dev.vars.example .dev.vars   # el mismo EDGE_SECRET que Django
npm run migrate:local && npm run dev
```

En Django, pon `EDGE_URL=http://localhost:8787` y ese `EDGE_SECRET`.

## Publicarlo y operarlo

- [Publicar sin costo](docs/operacion/publicar.md) en Render, Neon y Cloudflare
- [Respaldo y restauración](docs/operacion/respaldo-y-restauracion.md) · [Rotar llaves](docs/operacion/rotar-llaves.md)

Límites del plan gratuito: la primera visita tras 15 minutos sin uso tarda cerca de un minuto, los webhooks y horarios pueden retrasarse 1 o 2 minutos, y el buzón entrega hasta 40 webhooks por minuto.

[Producto](PRODUCT.md) · [Sistema de diseño](DESIGN.md) · [Cómo contribuir](CONTRIBUTING.md) · [Cambios](CHANGELOG.md)
