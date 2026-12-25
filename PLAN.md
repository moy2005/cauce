# Cauce: plan de desarrollo

Motor de automatización de procesos con flujos modelados como grafos acíclicos dirigidos (DAG), disparadores por webhook y horario, credenciales cifradas y trazas de cada ejecución. Es el **Proyecto 2** del documento de propuestas («Orquestador de Flujos de Trabajo»). No comparte código ni base de datos con Docta; solo reutiliza convenciones que ya funcionaron allí.

Fecha del plan: 20 de diciembre de 2026. Estado: **aprobado** el 20/12/2026. Fases 0 a 11 cerradas (v0.1.0 a v1.0.1); rediseño para quien no programa en v1.1.0. En línea: [cauce-beqh.onrender.com](https://cauce-beqh.onrender.com/).

**Contenido**

0. Nombre e identidad
1. Producto y alcance
2. Correcciones a la propuesta original
3. Arquitectura
4. Base de datos y normalización
5. Motor de ejecución
6. Plugins y plantillas
7. Patrones y reglas de código
8. Seguridad y pruebas de seguridad
9. Diseño de interfaz
10. Calidad: pruebas, CI y observabilidad
11. Fases
12. Riesgos y decisiones abiertas

---

## 0. Nombre e identidad

**Nombre público: Cauce.** Un cauce es por donde corre el agua sin desbordarse: el flujo de datos sigue un camino definido, se bifurca, se vuelve a unir y no se pierde si algo falla. Corto, en español, fácil de pronunciar y distinto de Docta.

- **Nombre técnico del repositorio:** `cauce` (paquete Python `cauce`).
- **Descripción corta:** «Automatiza procesos entre servicios con flujos que no se rompen.»
- **Descripción para portafolio:** «Orquestador de flujos tipo DAG en Django: ejecución paralela y distribuida, reintentos con backoff, credenciales cifradas y trazas por paso.»
- **Logo:** borrador en [logo/cauce-logo.svg](logo/cauce-logo.svg). Una C abierta formada por un flujo con tres nodos: inicio, bifurcación y destino (resaltado). Funciona en 16 px como favicon.
- **Alternativas** si «Cauce» no convence o está ocupado: *Relevo* (pasar el trabajo de un paso a otro), *Trama*, *Nodal*.
- **Fase 0:** comprobar que el nombre no choque con una marca registrada o un proyecto conocido del mismo rubro, y que el usuario de GitHub/dominio esté libre.

---

## 1. Producto y alcance

### Problema

Las empresas encadenan servicios aislados (formularios, Slack/Discord, correo, APIs propias, hojas de datos). Automatizar «cuando llegue X → valida → guarda → avisa» exige ejecutar pasos dependientes en orden, en paralelo cuando se pueda, reintentar lo que falla por causas pasajeras y dejar constancia de todo.

### Roles (por espacio de trabajo)

| Rol | Puede |
|---|---|
| Propietario | Todo, incluido borrar el espacio, gestionar miembros y rotar secretos |
| Editor | Crear y editar flujos, credenciales y disparadores; ejecutar y reintentar |
| Operador | Ver flujos, ejecutar manualmente, reintentar y cancelar ejecuciones |
| Lector | Ver flujos y ejecuciones (sin ver valores de credenciales nunca) |

Nadie, ni el propietario, puede leer el valor de una credencial después de guardarla: solo reemplazarla.

### Funciones (versión 1.0)

1. Cuentas, espacios de trabajo multiusuario y roles.
2. Credenciales cifradas por proveedor (HTTP genérico, SMTP, API de correo, Slack, Discord, Telegram, GitHub).
3. Editor de flujos: nodos, aristas, configuración por formulario generado desde el esquema del plugin, vista del grafo en SVG.
4. Validación del grafo al guardar: sin ciclos, un solo disparador raíz, todo nodo alcanzable, referencias de plantilla solo a nodos ancestros.
5. Versiones inmutables: publicar un flujo crea una versión; las ejecuciones en curso siguen con la suya.
6. Disparadores: webhook con firma HMAC, horario cron con zona horaria, ejecución manual con datos de prueba.
7. Motor distribuido: paralelismo por nodos listos, condiciones en aristas, ramas de error, reintentos con backoff exponencial y jitter, tiempo límite por paso y por ejecución.
8. Observabilidad: lista de ejecuciones con filtros, vista en vivo del grafo (verde, amarillo, rojo, gris), entrada/salida y error por paso, intentos, duración.
9. **Reintentar desde el paso fallido** reutilizando las salidas de los pasos que ya funcionaron.
10. Cancelar ejecuciones, pausar flujos, límite de ejecuciones simultáneas por flujo.
11. «Tablas» internas: colecciones de filas JSON por espacio, como destino sencillo sin depender de Google Sheets.
12. API REST documentada (OpenAPI) con tokens por espacio y alcances.
13. Bitácora de auditoría: quién cambió qué flujo, credencial o miembro.
14. Plantillas de ejemplo listas para probar.

### Requisitos no funcionales

| Atributo | Meta |
|---|---|
| Fiabilidad | Ninguna ejecución se pierde si el proceso se reinicia o el servicio se duerme a la mitad; se reanuda |
| Entrega | Al menos una vez por paso, con clave de idempotencia para que los destinos puedan descartar duplicados |
| Latencia | Webhook aceptado en < 300 ms en local (en el plan gratuito, ver §3) |
| Escala local | 50 ejecuciones simultáneas de un flujo de 10 nodos sin errores en el equipo de desarrollo |
| Seguridad | OWASP ASVS nivel 2 como guía; cero hallazgos altos en ZAP y Bandit al lanzar |
| Calidad | Cobertura ≥ 90 % en dominio, ≥ 80 % global; mypy estricto; Ruff sin excepciones |
| Accesibilidad | WCAG 2.2 AA; el estado nunca se comunica solo con color |
| Arranque | `docker compose up --build` levanta todo, con datos de ejemplo |

### Fuera de alcance (1.0)

Ejecución de código arbitrario del usuario (Python/JS), nodos de IA (Cauce no la necesita y la cuota gratuita de Cloudflare queda para Docta), editor de arrastrar y soltar, OAuth con Google, bucles dentro del flujo, facturación. Se anotan como posibles fases posteriores.

---

## 2. Correcciones a la propuesta original

La propuesta es un buen punto de partida, pero tiene huecos que un revisor técnico notaría:

| Propuesta | Problema | Corrección |
|---|---|---|
| Recorrer el DAG «nivel por nivel» con `group` y `chain` armados de antemano | Un nodo rápido espera al más lento de su nivel; con condiciones y reanudación el canvas fijo se vuelve inmanejable | **Planificación por nodos listos**: al terminar un paso se liberan los que ya tienen todas sus dependencias. Celery `group` se usa para despachar en paralelo los nodos listos (ADR 0003) |
| Todo el contexto en `ExecutionRun.context_data` (un JSON) | Dos pasos paralelos escriben el mismo campo: se pierden datos; además no hay historial por paso | Tabla `step_run` con salida propia por nodo; el contexto se arma leyendo las salidas de los ancestros |
| Nodos y aristas cuelgan del `Workflow` editable | Editar un flujo con ejecuciones en curso las rompe; no hay forma de saber qué grafo corrió | `workflow_version` inmutable; nodos y aristas pertenecen a la versión |
| `WorkflowEdge` guarda `workflow` además de `source` y `target` | Dependencia transitiva: se puede unir un nodo de un flujo con el de otro | Arista por clave compuesta `(version_id, source_key)` → nodo `(version_id, key)`; restricciones en la base |
| `trigger_type`, `cron_expression` y `webhook_secret` en `Workflow` | Mezcla conceptos y deja columnas nulas según el tipo; el secreto queda en texto plano | Tabla `trigger` con subtipos; secreto de webhook cifrado |
| `owner = User` en todo | Sin equipos ni roles | Espacio de trabajo + membresías con rol (multiinquilino) |
| `tenacity` dentro del paso | Reintentos invisibles que bloquean al worker | Reintentos del motor, persistidos en `step_attempt` y visibles en la interfaz |
| Jinja2 Sandbox «sin riesgo» | El sandbox evita acceso a atributos internos, pero no el agotamiento de recursos (`'a' * 10**9`) | Sandbox inmutable + límites de tamaño, tiempo y filtros permitidos (§6) |
| No menciona SSRF | El nodo HTTP podría pedir `169.254.169.254` o servicios internos | Filtro de red con resolución DNS fijada, sin redirecciones a IP privadas (§8) |
| No menciona repetición de webhooks | Una firma válida capturada se puede reenviar | Marca de tiempo en la firma + tolerancia de 5 min + id de evento único |
| Fernet «AES-128» sin rotación | Cambiar la llave obliga a recifrar a mano | `MultiFernet` con id de llave y comando de rotación |
| Estados como texto libre | Valores inválidos posibles | `TextChoices` + restricción `CHECK` en la base |

---

## 3. Arquitectura

### Estilo

**Monolito modular con puertos y adaptadores**, igual que Docta. Un solo despliegue, módulos con fronteras verificadas en CI por `import-linter`. El motor de ejecución depende de un puerto `Dispatcher`, no de Celery: así funciona con Celery en local y con un despachador embebido en el plan gratuito.

```mermaid
flowchart LR
  X[Servicio externo] -->|webhook firmado| E[Cloudflare Worker<br/>buzón en el borde]
  CF[Cloudflare Cron] -->|despertar firmado| W
  E -->|reenvío| W[Django<br/>web + API]
  U[Navegador<br/>HTML + HTMX] -->|HTTPS| W
  W --> P[(PostgreSQL<br/>fuente de verdad)]
  W -->|nodos listos| D{Dispatcher}
  D -->|local| R[(Redis)] --> C[Workers Celery]
  D -->|plan gratuito| T[Hilo embebido<br/>lee la cola en Postgres]
  B[Celery Beat / tick] --> W
  C --> P
  T --> P
  C --> S[APIs externas<br/>con filtro SSRF]
  T --> S
```

**Principio clave: PostgreSQL es la fuente de verdad, la cola es solo un aviso.** Cada paso vive como fila en `step_run`. Si Redis pierde un mensaje o el proceso muere, el «reconciliador» encuentra pasos con arrendamiento vencido y los vuelve a despachar.

### Tecnologías

Versiones a fijar con lockfile en la fase 1 (se comprueban en PyPI ese día).

| Capa | Elección | Motivo |
|---|---|---|
| Lenguaje | Python 3.13 | Igual que Docta: compatibilidad probada |
| Backend | Django 5.2 LTS + DRF + drf-spectacular | LTS hasta abril de 2028; OpenAPI automático |
| Base de datos | PostgreSQL 17 | JSONB, `SKIP LOCKED`, restricciones compuestas |
| Colas | Celery 5 + Redis (local), despachador embebido (gratuito) | Primitivas `group`/`chord`; en Render no hay workers gratis |
| Horarios | `cronsim` + `zoneinfo` (activo, v2.9 de nov. 2026; diseñado para horario de verano). Respaldo: `croniter`, que mantiene pallets-eco desde 2025 | Siguiente disparo con zona horaria y horario de verano |
| Plantillas | Jinja2 `ImmutableSandboxedEnvironment` | Mapear datos entre nodos sin ejecutar código |
| Esquemas | Pydantic v2 | Validar configuración de plugins y generar el formulario desde su JSON Schema |
| HTTP | `httpx` con transporte propio | Tiempos límite, tope de respuesta y filtro SSRF |
| Cifrado | `cryptography` (MultiFernet) | Cifrado autenticado (AES-128-CBC + HMAC-SHA256) con rotación |
| Interfaz | Plantillas Django + HTMX + django-cotton, CSS propio | Sin compilación, como Docta |
| Grafo | SVG generado en el servidor | Diseño por capas calculado en Python (§9) |
| Borde | Cloudflare Workers + D1 + Cron Triggers | Recibir webhooks y despertar el servicio sin costo |
| Correo local | Mailpit en Docker | Probar el nodo de correo sin enviar correos reales |
| Dependencias | `uv` | Un gestor, un lockfile |

### Módulos

| Módulo | Responsabilidad | Puede depender de |
|---|---|---|
| `shared` | Tipos base, errores, reloj, ids, resultado | Ninguno |
| `audit` | Bitácora | `shared` |
| `identity` | Usuarios, sesiones y 2FA | `shared`, `audit` |
| `workspaces` | Espacios, membresías, invitaciones, roles, **política de acceso** y tokens de API (ADR 0011) | `identity` |
| `vault` | Credenciales cifradas, rotación, redacción de secretos | `workspaces` |
| `graphs` | Algoritmos puros de grafo: Kahn, alcanzabilidad, ancestros, capas | `shared` (sin Django) |
| `plugins` | Clase base, registro, plugins incluidos, cliente HTTP seguro | `shared`, `vault` (solo puerto) |
| `templating` | Sandbox Jinja2, límites, análisis estático de referencias | `shared` |
| `workflows` | Flujos, versiones, nodos, aristas, validación y publicación | `graphs`, `plugins`, `templating`, `workspaces` |
| `engine` | Ejecuciones, pasos, intentos, planificador, reintentos, reconciliador | `workflows`, `plugins`, `vault`, `templating` |
| `triggers` | Webhooks, cron, manual, buzón del borde | `engine`, `workflows` |
| `datastore` | Tablas internas por espacio | `workspaces` |
| `insights` | Métricas y paneles (solo lectura) | Todos, nadie depende de él |

### Estructura del repositorio

```text
cauce/
├── config/settings/{base,local,test,production}.py
├── src/cauce/
│   ├── shared/
│   └── <modulo>/
│       ├── domain/          # reglas puras, sin Django
│       ├── application/     # casos de uso, puertos, DTO
│       ├── infrastructure/  # models, migrations, adaptadores, tareas
│       ├── interface/{web,api}/
│       └── api.py           # única entrada pública del módulo
├── edge/                    # Cloudflare Worker (TypeScript) + wrangler.jsonc
├── ui/{templates,static}/
├── tests/{unit,property,integration,authorization,security,contract,e2e,load}/
├── examples/                # flujos de ejemplo en JSON
├── infra/                   # Dockerfile, compose, scripts de respaldo
├── docs/{adr,arquitectura,operacion,seguridad}/
├── logo/
├── PRODUCT.md  DESIGN.md  CLAUDE.md  README.md  CHANGELOG.md
└── .github/workflows/
```

### Publicación sin costo (Render + Cloudflare)

Límites comprobados el 20/12/2026 en la documentación oficial de Render, Neon y Cloudflare; se revisan otra vez antes del lanzamiento.

| Pieza | Local | En línea | Límite / cuidado |
|---|---|---|---|
| Aplicación | Docker | Render, plan gratuito | 750 h al mes **por cuenta**; se duerme a los 15 min y tarda ~1 min en despertar; puede reiniciarse en cualquier momento |
| Base de datos | PostgreSQL | Neon gratuito (proyecto aparte de Docta) | Por proyecto: 1 GB, 100 CU-horas al mes, 5 GB de salida; se apaga a los 5 min sin uso. La base gratuita de Render caduca a los 30 días |
| Ejecución en segundo plano | Workers Celery + Redis | Despachador embebido (hilo dentro del servicio web) | Render no da workers gratis |
| Webhooks | Directo a Django | Cloudflare Worker guarda en D1 y reenvía | 100,000 peticiones/día; D1: 100,000 filas escritas/día (~12,000 webhooks: guardar y borrar, contando índices). KV no sirve: solo 1,000 escrituras/día |
| Cron | Celery Beat | Cloudflare Cron Trigger cada minuto | 5 cron por cuenta (Cauce usa 1); 10 ms de CPU y 50 subpeticiones por invocación: reenvía hasta 40 webhooks por minuto. Solo despierta a Render cuando hay algo pendiente |
| Correo | Mailpit | **API HTTP** del proveedor del usuario | Render gratis bloquea los puertos 465 y 587: SMTP solo funciona en local o en plan de pago (ADR 0010) |

**Cuidado con las horas gratis de Render.** Las 750 horas al mes son por cuenta, no por servicio. Si Cauce se mantiene despierto con un ping cada minuto, consume ~744 h y deja sin horas a Docta. Por eso el Worker de Cloudflare **no hace ping fijo**: Cauce guarda en el borde la hora de su próximo disparo (`next_wake_at`) y el Cron del Worker solo despierta a Render cuando llega esa hora o hay webhooks en el buzón.

**Buzón en el borde (Cloudflare Worker + D1)**

1. Recibe `POST /h/{id_publico}`, rechaza cuerpos > 256 KB y direcciones que Django no le dio, y limita cuántos guarda por dirección.
2. Guarda cuerpo crudo y cabeceras en D1, responde `202` al instante.
3. Reenvía a Render; si está dormido, el Cron lo despierta y reintenta hasta 24 h.
4. Django verifica la firma HMAC (el Worker **no** conoce los secretos) y confirma; el Worker borra la fila.

**Consecuencias**

- El software está completo en línea; lo limitado es el alojamiento: pocos pasos simultáneos (concurrencia 2 en el hilo embebido) y retraso de hasta ~1–2 min en cron y webhooks cuando el servicio duerme. Se documenta en el README.
- La demo completa con Celery, Beat y paralelismo real se muestra con `docker compose up`.
- Pasar a pago es cambiar configuración (`DISPATCHER=celery`), no código.

---

## 4. Base de datos y normalización

### Modelo entidad-relación

```mermaid
erDiagram
  USER ||--o{ MEMBERSHIP : tiene
  WORKSPACE ||--o{ MEMBERSHIP : agrupa
  WORKSPACE ||--o{ CREDENTIAL : guarda
  WORKSPACE ||--o{ WORKFLOW : contiene
  WORKSPACE ||--o{ API_TOKEN : emite
  WORKSPACE ||--o{ DATA_TABLE : contiene
  DATA_TABLE ||--o{ DATA_ROW : tiene
  WORKFLOW ||--o{ WORKFLOW_VERSION : publica
  WORKFLOW ||--o{ TRIGGER : expone
  WORKFLOW_VERSION ||--o{ NODE : define
  WORKFLOW_VERSION ||--o{ EDGE : define
  NODE ||--o{ EDGE : "sale / entra"
  CREDENTIAL ||--o{ NODE : usa
  WORKFLOW_VERSION ||--o{ RUN : ejecuta
  TRIGGER ||--o{ RUN : dispara
  RUN ||--o{ STEP_RUN : contiene
  NODE ||--o{ STEP_RUN : instancia
  STEP_RUN ||--o{ STEP_ATTEMPT : registra
  TRIGGER ||--o{ INBOUND_EVENT : recibe
  WORKSPACE ||--o{ AUDIT_EVENT : registra
```

### Tablas principales

Todas las llaves primarias son `uuid` v7 (ordenables por tiempo, no adivinables). Fechas en `timestamptz` (UTC).

| Tabla | Columnas clave | Restricciones |
|---|---|---|
| `workspace` | id, name, slug, created_at | `slug` único |
| `membership` | workspace_id, user_id, role | PK compuesta `(workspace_id, user_id)`; `role` en CHECK |
| `credential` | id, workspace_id, name, provider, ciphertext `bytea`, key_id, hint (últimos 4), created_by, created_at, replaced_at | único `(workspace_id, lower(name))`; `provider` y `key_id` en CHECK (ADR 0005) |
| `workflow` | id, workspace_id, name, status (`draft`/`active`/`paused`/`archived`), current_version_id, max_concurrency, created_by | único `(workspace_id, name)` |
| `workflow_version` | id, workflow_id, number, published_by, published_at, definition_hash | único `(workflow_id, number)`; **inmutable** (sin UPDATE, verificado con trigger SQL) |
| `node` | version_id, key (slug), plugin, plugin_version, config `jsonb`, credential_id, on_error (`stop`/`continue`), retry_max, timeout_s, position_x, position_y | PK compuesta `(version_id, key)` |
| `edge` | version_id, source_key, target_key, kind (`success`/`error`), condition | PK `(version_id, source_key, target_key, kind)`; FK compuestas a `node`; CHECK `source_key <> target_key` |
| `trigger` | id, workflow_id, kind (`webhook`/`cron`), name, enabled | ejecutar a mano no crea un disparador: `run.trigger_id` queda vacío |
| `webhook_trigger` | trigger_id (PK y FK), public_id único, secret_ciphertext, key_id, signature_mode, last_rejected_at, last_rejection | 1:1 con `trigger` |
| `cron_trigger` | trigger_id (PK y FK), expression, timezone, next_fire_at, last_fired_at, last_skipped_at, overlap (`skip`/`queue`) | 1:1 con `trigger` |
| `inbound_event` | id, trigger_id, external_event_id, received_at, body_sha256, run_id | único `(trigger_id, external_event_id)` → descarta repetidos |
| `run` | id, version_id, trigger_id, status, input `jsonb`, idempotency_key, parent_run_id (reintento), started_at, finished_at, deadline_at | único `(version_id, idempotency_key)`; status en CHECK |
| `step_run` | id, run_id, node_key, status, remaining_deps, output `jsonb`, error_code, error_message, lease_owner, lease_until, queued_at, started_at, finished_at | único `(run_id, node_key)`; FK compuesta `(version, node_key)` vía run |
| `run_daily` | workflow_id, day, succeeded, failed, cancelled, timed_out | PK `(workflow_id, day)`; totales de las ejecuciones ya borradas |
| `step_attempt` | step_run_id, number, started_at, finished_at, outcome, http_status, error, duration_ms | PK `(step_run_id, number)` |
| `data_table` / `data_row` | tabla por espacio; fila con `values jsonb` | único `(workspace_id, name)` |
| `api_token` | id, workspace_id, prefix, token_sha256, scopes, expires_at, last_used_at | `token_sha256` único |
| `audit_event` | id, workspace_id, actor_id, action, target_type, target_id, metadata, ip, at | solo inserción |

### Cómo se cumple la normalización

- **1FN:** valores atómicos. Los intentos de un paso son filas en `step_attempt`, no un arreglo; los subtipos de disparador son tablas propias en vez de columnas que quedan nulas.
- **2FN:** en tablas con llave compuesta (`node`, `edge`, `membership`, `step_attempt`) cada columna depende de la llave completa. Ejemplo: `edge.condition` depende del trío origen-destino-tipo, no solo del origen.
- **3FN:** se eliminó la dependencia transitiva `edge.workflow → node.workflow`; el flujo se deduce de la versión. `run` no guarda `workflow_id` porque se obtiene de `version_id`.
- **FNBC:** cada determinante es llave candidata; por ejemplo `public_id` del webhook es único y determina el disparador.
- **Desnormalizaciones deliberadas (documentadas en ADR):**
  - `node.config` y `step_run.output` son `jsonb`: su forma depende del plugin. La consistencia la garantiza el esquema Pydantic del plugin al guardar, y `plugin_version` permite migrar configuraciones viejas.
  - `step_run.remaining_deps` es un contador derivable de las aristas; se guarda para liberar nodos con un `UPDATE ... RETURNING` atómico sin recalcular el grafo.
  - `workflow.current_version_id` acelera la vista principal.
  - `definition_hash` evita publicar dos versiones idénticas.

### Índices

- `step_run (status, lease_until) WHERE status IN ('queued','running')`: parcial, para el reconciliador.
- `step_run (run_id)` y `run (version_id, started_at DESC)`: vistas de ejecuciones.
- `cron_trigger (next_fire_at) WHERE next_fire_at IS NOT NULL`: búsqueda de horarios vencidos.
- `run (status) WHERE status IN ('queued','running')`: límite de concurrencia por flujo.
- GIN en `data_row.values` solo si las consultas lo justifican (medir antes).

### Retención y tamaño

Neon gratuito tiene poco espacio: las salidas de paso se truncan a 64 KB (con aviso), y las ejecuciones se borran a los 30 días (cada espacio puede elegir 7, 15, 30 o 90) con una tarea programada. Las métricas agregadas se conservan en `run_daily` (flujo, día y total por estado), que se llena en la misma transacción que borra.

### Migraciones

Una migración por cambio, revisada; patrón expandir-contraer para cambios sin detener el servicio; `makemigrations --check` en CI.

---

## 5. Motor de ejecución

### Estados

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> queued: dependencias resueltas
  pending --> skipped: ninguna arista entrante tomada
  queued --> running: worker toma el arrendamiento
  running --> succeeded
  running --> retrying: error transitorio
  retrying --> queued: tras backoff
  running --> failed: error permanente o sin intentos
  queued --> cancelled
  running --> cancelled
```

Ejecución (`run`): `queued → running → succeeded | failed | cancelled | timed_out`.

### Algoritmo

1. **Disparo:** en una transacción se crea el `run` y un `step_run` por nodo en `pending` con `remaining_deps` = número de aristas entrantes. Al confirmar (`transaction.on_commit`) se llama a `advance(run)`. Así nunca se encola algo que no existe en la base.
2. **`advance(run)`:** `SELECT ... WHERE run_id = ? AND status = 'pending' AND remaining_deps = 0 AND taken_deps > 0 FOR UPDATE SKIP LOCKED` → pasan a `queued` y se despachan juntos (`group` en Celery).
3. **`execute_step(step)`:** toma un arrendamiento (`lease_until = now + timeout + 60 s`), arma el contexto con las salidas de sus ancestros, renderiza la configuración, descifra la credencial en memoria, ejecuta el plugin, guarda salida e intento.
4. **Al terminar:** para cada arista saliente evalúa su condición. En el destino, `remaining_deps` baja siempre y `taken_deps` sube solo si se cumple (`UPDATE ... RETURNING`, ADR 0003). Un nodo cuyas aristas entrantes están todas resueltas y ninguna tomada pasa a `skipped`, y el salto se propaga hacia abajo.
5. **Error:** si el nodo tiene arista `error`, se sigue por ahí; con `on_error=continue` sus descendientes de éxito se saltan; con `stop` la ejecución falla y se cancelan los pendientes.
6. **Fin:** cuando no quedan pasos `pending/queued/running/retrying/waiting`, el `run` se cierra con su estado final.

**Reconciliador** (cada minuto, en Beat o en el despertar del Worker): reintenta pasos con arrendamiento vencido, vuelve a despachar avisos perdidos, retoma ejecuciones que nadie avanza, dispara horarios vencidos, cierra ejecuciones que pasaron `deadline_at` y borra datos viejos.

### Reintentos

| Error | Tipo | Acción |
|---|---|---|
| Timeout, conexión, 408, 429, 500, 502, 503, 504 | Transitorio | Reintentar |
| 400, 401, 403, 404, 422, config inválida, plantilla inválida | Permanente | Fallar de inmediato |

- Backoff exponencial con *full jitter*: `espera = random(0, min(tope, base · 2^intento))`, base 5 s, tope 10 min; si la respuesta trae `Retry-After`, se respeta.
- Intentos máximos por nodo (por defecto 3, máximo 10).
- Cada plugin recibe una **clave de idempotencia** estable (`run_id:node_key`); el nodo HTTP la envía como cabecera `Idempotency-Key`.

### Concurrencia y disparos repetidos

- `workflow.max_concurrency`: si se alcanza, la ejecución queda en `queued`.
- Cron con `overlap`: `skip` (no dispara si la anterior sigue) o `queue`.
- Si el servicio estuvo dormido y se saltó varios horarios, solo se ejecuta **el último** (política de disparo perdido, configurable).
- Webhooks repetidos: único `(trigger_id, external_event_id)`.

### Reintentar desde el fallo

Crea un `run` hijo (`parent_run_id`) con la misma versión y entrada; los pasos que tuvieron éxito se copian como `succeeded` con su salida y el resto empieza en `pending`.

---

## 6. Plugins y plantillas

### Contrato

```python
class ActionPlugin(ABC, Generic[ConfigT, OutputT]):
    key: ClassVar[str]  # "http_request"
    version: ClassVar[int]
    Config: ClassVar[type[ConfigT]]  # modelo Pydantic
    credential_provider: ClassVar[str | None]

    @abstractmethod
    def execute(self, config: ConfigT, ctx: StepContext) -> OutputT: ...
```

- Registro con decorador `@register_plugin` y descubrimiento al arrancar; la registración duplicada falla.
- `StepContext` expone solo lo necesario: credencial descifrada, clave de idempotencia, cliente HTTP seguro, reloj y logger con redacción. Nada de acceso al ORM.
- Errores tipados: `TransientError`, `PermanentError`, `ConfigError`.
- Prueba de contrato común que corre contra **todos** los plugins registrados.

### Plugins incluidos (1.0)

`http_request`, `transform` (mapear JSON con plantillas), `condition`, `filter`, `wait` (hasta 15 min), `set_variables`, `send_email` (adaptadores SMTP y API HTTP; en Render gratis solo API), `slack_message`, `discord_message`, `telegram_message`, `github_issue`, `datastore_insert` / `datastore_query`.

### Plantillas

- Sintaxis: `{{ trigger.body.email }}`, `{{ nodes.fetch_user.output.id | upper }}`.
- `ImmutableSandboxedEnvironment`, `StrictUndefined`, filtros en lista blanca, sin `range` grande ni acceso a atributos privados.
- Límites: plantilla ≤ 8 KB, resultado ≤ 256 KB, 100 ms de render por campo.
- **Análisis estático al publicar:** se recorre el AST de cada plantilla; si referencia un nodo que no es ancestro, la publicación falla con mensaje claro («`send_slack` usa `fetch_user`, que no corre antes»).
- Las condiciones de arista usan el mismo motor en modo expresión.

---

## 7. Patrones y reglas de código

### Patrones, solo donde resuelven algo

| Patrón | Dónde | Para qué |
|---|---|---|
| Registry + Strategy | Plugins | Añadir integraciones sin tocar el motor (abierto/cerrado) |
| Command | `execute_step` | Cada paso es un comando serializable y reintentable |
| Ports & Adapters | `Dispatcher`, `Clock`, `SecretCipher`, `HttpClient` | Celery o embebido; pruebas sin red |
| State | Transiciones de `step_run` y `run` | Transiciones válidas en un solo lugar; las inválidas lanzan error |
| Unit of Work | Casos de uso | Una transacción por caso de uso + `on_commit` |
| Specification | Política de acceso | `can(user, action, resource)` reutilizable en vistas, API y consultas |

### Reglas

- Dominio sin Django: `graphs`, `templating` y la lógica de estados se prueban sin base.
- Vistas delgadas: validan entrada, llaman un caso de uso, devuelven respuesta.
- **Toda consulta filtra por espacio de trabajo** con un manager `for_workspace()`; un test de arquitectura falla si una vista usa `.objects` directo en modelos con inquilino.
- Type hints en todo, mypy estricto, Ruff (incluye reglas `S` de seguridad), funciones < 40 líneas como guía.
- Nada de `print`, `eval`, `pickle`, `yaml.load` inseguro ni `shell=True`.
- Commits convencionales, ramas cortas, un PR por entrega, CHANGELOG generado (como Docta). Git lo ejecuta la persona.
- Cada decisión con impacto queda como ADR corto.

**ADR iniciales:** 0001 monolito modular · 0002 Postgres como fuente de verdad · 0003 planificación por nodos listos vs canvas fijo · 0004 versiones inmutables · 0005 MultiFernet y rotación · 0006 sandbox Jinja2 con límites · 0007 despachador embebido en plan gratuito · 0008 buzón de webhooks en Cloudflare · 0009 HTMX + SVG en servidor en lugar de React Flow.

---

## 8. Seguridad y pruebas de seguridad

### Amenazas y controles

| Amenaza | Control |
|---|---|
| **SSRF** desde `http_request` | Solo `http/https`; resolver DNS, rechazar IP privadas, loopback, link-local (`169.254.0.0/16`), CGNAT, IPv6 equivalentes; conectar a la IP ya validada (evita *DNS rebinding*); revalidar cada redirección (máx. 3); tope de respuesta 5 MB; timeout 30 s |
| **SSTI** en plantillas | Sandbox inmutable, filtros en lista blanca, límites de tiempo y tamaño |
| Robo de credenciales | Cifrado en reposo; llaves solo en variables de entorno; campos de solo escritura en API; el id de la credencial va dentro del texto cifrado y se verifica al descifrar (no se pueden intercambiar cifrados entre filas) |
| Fuga de secretos en trazas | Redacción: cualquier valor de credencial que aparezca en salida, error o log se reemplaza por `•••` |
| Webhook falsificado o repetido | HMAC-SHA256 sobre `id.timestamp.cuerpo` (Standard Webhooks), comparación en tiempo constante, tolerancia 5 min, id de evento único |
| IDOR entre espacios | Filtro por inquilino obligatorio + pruebas de autorización por cada endpoint |
| Escalada de rol | Política central; matriz rol × acción probada |
| Fuerza bruta / abuso | Argon2, bloqueo progresivo, límites por IP y por token, 2FA TOTP opcional, Cloudflare Turnstile en registro |
| Agotamiento de recursos | Máx. nodos por flujo (100), concurrencia por flujo, cuota diaria de ejecuciones en plan gratuito, tope de payload |
| XSS / CSRF / clickjacking | Autoescape, CSP estricta sin `unsafe-inline`, CSRF de Django, `X-Frame-Options: DENY`, cookies `Secure`/`HttpOnly`/`SameSite` |
| Cadena de suministro | Lockfile con hashes, `pip-audit`, Dependabot, gitleaks en pre-commit y CI |
| Repudio | Bitácora de auditoría solo inserción |

### Pruebas de seguridad

- **Suite SSRF:** lista de URLs maliciosas (`127.0.0.1`, `[::1]`, `0x7f000001`, `169.254.169.254`, dominio que resuelve a IP privada, redirección a interna). Todas deben fallar.
- **Suite SSTI:** cargas típicas (`{{ ''.__class__.__mro__ }}`, `{{ cycler.__init__.__globals__ }}`, cadenas gigantes). Todas deben fallar sin tumbar al worker.
- **Firmas:** firma inválida, vencida, repetida, cuerpo modificado → 401 / descartado.
- **Autorización:** prueba parametrizada que recorre cada endpoint con cada rol y con usuario de otro espacio.
- **Secretos:** ninguna respuesta de API, HTML, log o salida de paso contiene el valor de una credencial de prueba.
- **Fuzzing de grafos** con Hypothesis: definiciones aleatorias nunca causan error 500.
- **Escaneo:** Bandit/Ruff S, Semgrep, pip-audit, gitleaks en cada PR; OWASP ZAP activo y con sesión iniciada contra el entorno de Docker en CI nocturno.
- Modelo de amenazas en `docs/seguridad/amenazas.md`, revisado en la fase de endurecimiento.

---

## 9. Diseño de interfaz

Identidad propia, distinta de Docta (grafito y chartreuse).

### Dirección: «Plano técnico»

Tablero de control sobrio, como un diagrama de ingeniería: fondo papel, líneas finas, cuadrícula sutil en el lienzo del grafo, mucho espacio y datos monoespaciados.

### Paleta

| Token | Valor | Uso |
|---|---|---|
| `--ink` | `#10223A` | Texto, barra lateral, logo |
| `--paper` | `#F7F5F0` | Fondo |
| `--line` | `#D9D6CE` | Bordes y cuadrícula |
| `--accent` | `#1F7A8C` (agua) | Acciones principales, enlaces |
| `--ok` | verde `#2E7D4F` | Paso completado |
| `--run` | ámbar `#B7791F` | En ejecución (con pulso suave, que respeta `prefers-reduced-motion`) |
| `--fail` | rojo `#B42318` | Fallido |
| `--idle` | gris `#8A8F98` | Pendiente / saltado (con trama rayada) |

Contraste AA comprobado con script en CI; modo oscuro en una fase posterior. Cada estado lleva además ícono y texto.

### Tipografía y forma

IBM Plex Sans para interfaz y IBM Plex Mono para claves, JSON y tiempos (licencia OFL, alojadas en el proyecto). Radios de 6 px, nodos como tarjetas con borde de 1.5 px.

### Grafo en SVG generado en Python

1. Capas por camino más largo desde el disparador (a partir del orden de Kahn).
2. Orden dentro de cada capa con la heurística del baricentro para reducir cruces.
3. Aristas como curvas Bézier; las de error en línea discontinua; las no tomadas atenuadas.
4. Durante una ejecución, HTMX refresca solo el SVG cada 1.5 s y se detiene al terminar (ADR 0009). Clic en un nodo abre su panel de entrada, salida, intentos y error.

### Pantallas

Inicio de sesión · Panel del espacio (ejecuciones recientes, tasa de éxito, fallos) · Lista de flujos · Editor de flujo (grafo + panel del nodo con formulario generado del esquema) · Disparadores (URL de webhook, ejemplo de firma en curl, próximo disparo cron) · Ejecuciones (filtros por estado, flujo, fecha) · Detalle de ejecución en vivo · Credenciales · Tablas · Miembros y roles · Tokens de API · Bitácora.

### Estados obligatorios en cada vista

Vacío (con plantilla para empezar), cargando, error con acción, sin permiso, y datos extremos (nombres largos, 100 nodos, salidas enormes).

---

## 10. Calidad: pruebas, CI y observabilidad

### Pirámide de pruebas

| Nivel | Qué cubre | Herramientas |
|---|---|---|
| Unitarias | Kahn, ancestros, capas, backoff, clasificación de errores, transiciones de estado, plantillas | pytest |
| Propiedades | Para cualquier DAG aleatorio el orden respeta todas las aristas; añadir una arista hacia atrás siempre se rechaza; la salida del layout no tiene nodos superpuestos | Hypothesis |
| Integración | Motor completo contra PostgreSQL real; Celery real en compose | pytest-django, testcontainers |
| Fallos simulados | API que responde 429/503/401, timeouts, worker que muere a mitad de paso y se reanuda, Redis caído, mensaje duplicado | respx, inyección de fallas |
| Autorización y seguridad | §8 | pytest parametrizado |
| Contrato | Todos los plugins cumplen la interfaz; OpenAPI sin cambios rotos | schemathesis |
| Extremo a extremo | Crear flujo → publicar → webhook → ver grafo en verde | Playwright |
| Carga | 50 ejecuciones simultáneas de 10 nodos | `infra/pruebas/correr.py` |

Prueba emblemática para el README: **un grafo con ciclo se rechaza con HTTP 400** y explica qué nodos forman el ciclo.

### CI (GitHub Actions)

Ruff, formato, mypy estricto, import-linter, pytest con cobertura y Postgres de servicio, `makemigrations --check`, Bandit, Semgrep, pip-audit, gitleaks, contraste de colores; nocturno: ZAP, carga y restauración de una copia.

### Observabilidad

Logs JSON con structlog y `run_id`/`step_id` en cada línea; `/healthz` y `/readyz`; métricas en la base: tasa de éxito, duración p50/p95 por plugin, reintentos por destino, pasos en cola. Todo visible en el panel `insights`.

---

## 11. Fases

Estimación para **una persona con ~15 horas por semana**, igual que Docta. Se ajusta al cerrar la fase 1. Cada fase termina en una versión etiquetada y solo se cierra con todos sus criterios cumplidos y CI en verde.

| Fase | Semanas | Acumulado |
|---|---|---|
| 0. Definición y entorno | 0.5 | 0.5 |
| 1. Cimientos | 1 | 1.5 |
| 2. Sistema de diseño e identidad | 1 | 2.5 |
| 3. Identidad, espacios y roles | 1.5 | 4 |
| 4. Bóveda de credenciales | 1 | 5 |
| 5. Flujos, versiones y validación del grafo | 2 | 7 |
| 6. Plugins y plantillas | 1.5 | 8.5 |
| 7. Motor de ejecución | 2.5 | 11 |
| 8. Disparadores y buzón en el borde | 1.5 | 12.5 |
| 9. Observabilidad y vista en vivo | 1.5 | **14: demo completa** |
| 10. Endurecimiento | 1.5 | 15.5 |
| 11. Lanzamiento | 1 | 16.5 |

**Fase 0. Definición y entorno.** PRODUCT.md (glosario e historias de usuario), comprobar nombre, límites de Render/Neon/Cloudflare y mantenimiento de librerías; ADR 0001–0003. *Hecho:* plan aprobado y límites confirmados. **Cerrada el 20/12/2026.**

**Fase 1. Cimientos.** Repo con `uv`, settings por ambiente, Docker Compose (web, worker, beat, db, redis, mailpit), módulos vacíos con import-linter, CI completo, `/healthz`, pre-commit. *Hecho:* `docker compose up --build` levanta todo y CI pasa.

**Fase 2. Sistema de diseño.** Tokens CSS, componentes cotton (botón, campo, tabla, insignia de estado, diálogo), logo final, favicon, página de muestra. *Hecho:* DESIGN.md y componentes con sus estados y contraste AA. **Cerrada el 21/12/2026 (v0.2.0).**

**Fase 3. Identidad y espacios.** Registro, sesión, Argon2, 2FA TOTP, espacios, invitaciones, roles, política `can()`, bitácora, tokens de API. *Hecho:* matriz rol × acción probada; pruebas de IDOR en verde. Quedan para después, porque necesitan correo confiable en producción (ADR 0010, fase 11): recuperar la contraseña por correo y verificar el correo al registrarse. Cloudflare Turnstile en el registro pasa a la fase 10. El secreto TOTP se cifra con la bóveda en la fase 4.

**Fase 4. Bóveda.** MultiFernet, credenciales de solo escritura, comando de rotación, redacción en logs, cifrado del secreto TOTP de la fase 3. *Hecho:* prueba de rotación sin pérdida y prueba de «el secreto nunca aparece». Guía: docs/operacion/rotar-llaves.md. Borrar una credencial que use un flujo se bloquea en la fase 5, cuando existan los flujos.

**Fase 5. Flujos y grafo.** Modelos, versiones inmutables, validador (Kahn con ciclo explicado, raíz única, alcanzabilidad, referencias de plantilla), layout y SVG, editor por formularios. *Hecho:* pruebas de propiedades; ciclo → 400 con nodos culpables. Decisión: ADR 0004. Borrar una credencial que usa cualquier versión de un flujo queda bloqueado (pendiente de la fase 4). **Cerrada el 21/12/2026.**

**Fase 6. Plugins y plantillas.** Contrato, registro, cliente HTTP con filtro SSRF, sandbox con límites, plugins incluidos, formulario generado desde JSON Schema. *Hecho:* suites SSRF y SSTI en verde; prueba de contrato para todos. Decisión: ADR 0006. Incluye las tablas internas (módulo `datastore`), que usan los pasos «Guardar fila» y «Buscar filas». La configuración se valida al publicar; el borrador la acepta incompleta. El motor de la fase 7 arma el contexto de cada paso con `plugins.infrastructure.context.live_context`. **Cerrada el 21/12/2026.**

**Fase 7. Motor.** `run`/`step_run`/`step_attempt`, planificador por nodos listos, puerto `Dispatcher` (Celery y embebido), condiciones, ramas de error, saltos propagados, reintentos con jitter, reconciliador, cancelación, reintentar desde el fallo. *Hecho:* pruebas de fallos simulados (worker muerto, 429, 401, duplicados) en verde. Decisiones: ADR 0003 (dos contadores) y ADR 0007 (despachador embebido). «Esperar» queda agendado (`waiting`) sin ocupar un hilo. Por ahora se ejecuta con `manage.py run_workflow`; los disparadores son la fase 8 y las pantallas de ejecuciones, la 9. **Cerrada el 21/12/2026.**

**Fase 8. Disparadores.** Webhook con HMAC y anti-repetición, cron con zona horaria y política de solapamiento, ejecución manual, Worker de Cloudflare con D1 y despertar inteligente. *Hecho:* webhook llega aunque Render esté dormido; cron no consume horas de más. Las dos se comprobaron en local con `wrangler dev` y Django apagado; el despliegue es de la fase 11. Decisión: ADR 0008. Cambios frente al plan: firma Standard Webhooks (el id va firmado) y modo GitHub; no hay disparador de tipo `manual`; tras dormir se recupera siempre solo el último turno, sin opción para cambiarlo; `run.trigger_id` no es llave foránea, para conservar el historial al borrar un disparador. Se agregó pausar y reanudar un flujo (función 10), que faltaba. **Cerrada el 21/12/2026.**

**Fase 9. Observabilidad.** Lista y detalle de ejecuciones, grafo en vivo con colores, panel de nodo, métricas, plantillas de ejemplo cargables. *Hecho:* demo de punta a punta sin tocar la base a mano: cuenta nueva, ejemplo cargado, publicado, ejecutado, con fallo corregido y reintentado, todo en el navegador y también como prueba automática. Cambios frente al plan: la vista en vivo actualiza el grafo, la lista de pasos y el panel, y responde 204 si nada cambió; la entrada de cada paso no se guarda, se reconstruye con la versión y las salidas; el inicio del flujo admite datos de ejemplo. La retención configurable por espacio pasó a la fase 10. **Cerrada el 21/12/2026.**

**Fase 10. Endurecimiento.** ZAP, Semgrep, revisión del modelo de amenazas, prueba de carga, CSP, retención, respaldo y restauración probados, datos extremos en la interfaz. *Hecho:* cero hallazgos altos ni medios en Semgrep y ZAP; [modelo de amenazas](docs/seguridad/amenazas.md) revisado; [restauración](docs/operacion/respaldo-y-restauracion.md) documentada y probada cada noche; [50 ejecuciones simultáneas de 10 pasos](docs/operacion/prueba-de-carga.md) sin errores; 22 pantallas revisadas con datos extremos en computadora y teléfono. Cambios frente al plan: la carga usa un script propio en lugar de Locust, porque debe firmar los webhooks y comprobar la base; el tope de simultáneas sigue siendo por flujo, y por espacio hay cuota diaria (ADR 0012). **Cerrada el 22/12/2026.**

**Fase 11. Lanzamiento.** Render + Neon + Cloudflare, README con diagrama, ADR, GIF y video de 90 s, v1.0.0. *Hecho:* un reclutador puede probarlo en línea y en local en menos de 5 minutos. Incluye lo que quedó de la fase 3: recuperar la contraseña y confirmar el correo (ADR 0010). Cambio frente al plan: en lugar de un espacio de ejemplo común que se reinicia cada día, cada visita recibe el suyo y se borra a las 24 horas (ADR 0013).

---

## 12. Riesgos y decisiones abiertas

### Riesgos

| Riesgo | Mitigación |
|---|---|
| Horas gratuitas de Render compartidas con Docta | Despertar solo cuando hay trabajo; medir horas en la fase 8 |
| Límites de D1, Cron o Neon cambian | Se comprueban en fases 0 y 11; el buzón del borde es reemplazable (puerto) |
| El hilo embebido compite con las peticiones web | Concurrencia 2, pasos con timeout, `wait` largo no ocupa hilo (se reprograma) |
| Alcance crece (editor visual, OAuth, código del usuario) | Fuera de 1.0; se listan como fases futuras |
| Usuarios guardan secretos reales en la demo pública | Aviso visible; demo con espacio de ejemplo que se reinicia cada día |

### Decisiones tomadas

1. ~~Nombre~~ **Decidido (20/12/2026):** Cauce.
2. ~~Editor del grafo~~ **Decidido (20/12/2026):** formularios + SVG generado en el servidor (ADR 0009). React Flow queda fuera de 1.0.
3. ~~Ubicación~~ **Decidido (20/12/2026):** `C:\Users\moyra\Documents\cauce`.
