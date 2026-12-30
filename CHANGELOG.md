# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones con [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Agregado

- Recuperar la contraseña y confirmar el correo usan un código de 6 dígitos. En el correo aparece primero y en grande, con un botón para seguir sin escribirlo.
- La página del código tiene seis cuadros: se llena al pegar o escribir, se envía sola y avisa al momento si es correcto. También se usa en la verificación en dos pasos.
- Al crear una cuenta se pide el código; se puede dejar para después.
- `/health/ready` dice si el último correo falló y por qué.
- El correo con Brevo se configura con `BREVO_API_KEY`, `BREVO_FROM_EMAIL` y `BREVO_FROM_NAME`. Las variables `EMAIL_*` siguen funcionando.

## [1.1.0] - 2026-12-25

### Cambiado

- Los horarios se eligen por días y hora («Cada lunes a las 9:00»). La expresión cron sigue disponible como horario avanzado.
- Las tablas se llenan dato por dato, sin JSON, y su nombre puede escribirse con espacios y acentos.
- «Conectar una cuenta» muestra primero Slack, Discord, Telegram y correo, y dice cómo obtener cada clave.
- Textos más claros en ajustes, permisos, registro de cambios y avisos de otros programas.
- Editor de flujos nuevo: el diagrama va de arriba abajo y llena la pantalla, el paso elegido se edita al lado y un «+» agrega pasos en cualquier lugar. Al quitar un paso intermedio, el anterior y el siguiente quedan unidos.
- Los datos de un paso se escriben en filas de nombre y valor en lugar de JSON, y los datos de los pasos anteriores se insertan con un toque. La API no cambia.
- Los pasos se nombran con palabras normales («Enviar recibo») y los tipos de paso tienen nombres más claros.
- Diseño, Historial, Arranque automático y Versiones de un flujo están en pestañas.
- Inicio muestra primero los flujos detenidos, con botón para reintentar; el aviso desaparece cuando
  el flujo vuelve a correr. Después van las cifras y lo más reciente.
- Historial, lista de flujos y detalle de una ejecución, con palabras comunes y tablas que caben en
  el celular.
- Portada nueva, contada para quien llega por primera vez: para qué sirve, cómo se usa, qué pasa si algo falla y un ejemplo que se mueve.
- Colores, letra e ícono nuevos. Los avisos y el menú ya no llevan líneas de color, y las secciones ya no van dentro de cajas.
- Menú más corto y con palabras comunes: «Inicio», «Historial», «Arranque automático» y «Cuentas conectadas». Personas, registro de cambios y tokens pasan a «Ajustes del espacio».

### Eliminado

- Catálogo de componentes en `/dev/componentes/`.

## [1.0.1] - 2026-12-23

### Cambiado

- En local, la imagen se construye una sola vez y ya no baja las herramientas de desarrollo: la mitad de descarga en librerías y 190 MB menos en disco. Las pruebas en Docker usan su propia imagen.

## [1.0.0] - 2026-12-23

### Añadido

- Fase 11: lanzamiento. «Probar sin cuenta» abre un espacio propio con ejemplos y lo borra a las 24 horas.
- Recuperar la contraseña por correo y confirmar la dirección al registrarse.
- Correo del sistema por API HTTP (Brevo, Resend o Postmark), porque Render gratis bloquea SMTP.
- Publicación automática: con las pruebas en verde, GitHub aplica las migraciones y pide el despliegue.
- `infra/despliegue/preparar.py` prepara Neon y Cloudflare; `comprobar.py` revisa el sitio ya publicado.
- `/health/live` muestra qué cambio está publicado.
- Guía de publicación, ADR 0010 y 0013, video y GIF.
- Variables `EMAIL_API_SERVICE`, `EMAIL_API_KEY` y `DEMO_ENABLED`.

### Cambiado

- Con correo configurado, solo invita quien confirmó el suyo.
- El correo se envía aparte: si el servicio falla, la página no da error.
- El paso «Enviar correo» con Brevo respeta el nombre del remitente.

### Corregido

- La vista en vivo podía tardar 5 segundos en mostrar el primer cambio; ahora, 1.5 como mucho.
- Los archivos estáticos ya no se ofrecen a otros sitios (`Access-Control-Allow-Origin`).

## [0.10.0] - 2026-12-22

### Añadido

- Fase 10: endurecimiento. Cada espacio elige cuánto guarda sus ejecuciones: 7, 15, 30 o 90 días.
- Copias de la base con `docker compose run --rm respaldar`, restauración que nunca escribe sobre una base ocupada y `check_restore`, que confirma que todo está completo y que los secretos abren.
- Cloudflare Turnstile en el registro (opcional).
- Límites: peticiones por minuto de cada token, ejecuciones por día, 200 flujos por espacio y 20 espacios por persona.
- Modelo de amenazas, prueba de carga y guía de restauración.
- Semgrep en cada PR; carga, restauración y escaneo activo de OWASP ZAP cada noche.
- Páginas propias para errores del servidor y para formularios vencidos.
- Variables `CLIENT_IP_HEADER`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY`, `API_REQUESTS_PER_MINUTE`, `RUNS_PER_DAY` y `DATABASE_POOL_SIZE`.

### Seguridad

- La dirección IP de quien visita ya no se puede falsificar para saltarse los límites de intentos.
- Con una sesión abierta ya no se puede probar la contraseña sin límite.
- Política de contenido estricta: ningún script ni estilo en línea, ni de otros sitios.
- Las páginas con datos no se guardan en cachés compartidas.

### Corregido

- El servicio web abría una conexión a PostgreSQL por petición y podía agotarlas.
- Tras restaurar una copia o un apagón largo, los pasos a medias de ejecuciones viejas ya no repiten sus llamadas.
- Dos cambios al mismo tiempo sobre lo mismo ya no dan error 500: uno se guarda y el otro recibe un aviso.
- Un carácter nulo en un formulario o en una dirección ya no da error 500.
- Las sesiones vencidas se borran de la base.
- Los nombres muy largos ya no desbordan el menú, los títulos ni los formularios.
- En el teléfono, la página de miembros ya no se desplaza hacia los lados.
- El ícono de estado ya no tapa el nombre del paso en el grafo; los grafos muy altos se desplazan dentro de su recuadro.

## [0.9.0] - 2026-12-21

### Añadido

- Fase 9: observabilidad. Lista de ejecuciones del espacio con filtros por estado, flujo y fecha.
- Detalle de cada ejecución con el grafo en vivo: cada paso cambia de color, ícono y texto sin recargar la página, y se ve qué camino se tomó.
- Panel de cada paso con su entrada ya resuelta, su salida, sus intentos y su error.
- Botones para cancelar una ejecución y para reintentarla desde el fallo.
- Panel del espacio: tasa de éxito, ejecuciones por día, fallos recientes y tiempos por tipo de paso.
- Cinco flujos de ejemplo que se cargan con un clic y no piden credenciales.
- Datos de ejemplo en el inicio de un flujo: aparecen ya escritos al ejecutarlo a mano.
- API v1: lista de ejecuciones del espacio, cancelar y reintentar.

### Cambiado

- Al entrar a un espacio se abre su panel.
- Los totales por día se conservan después de borrar las ejecuciones de más de 30 días.
- Los pasos corren más rápido: el cliente HTTP se crea solo si el paso lo usa y los certificados se cargan una vez.

### Corregido

- La API devolvía a veces los pasos de una ejecución en otro orden.
- Si la sesión vence con una página abierta, la página se recarga y pide entrar.

## [0.8.0] - 2026-12-21

### Añadido

- Fase 8: disparadores. Webhooks firmados con Standard Webhooks o con la firma de GitHub; descartan repetidos y firmas con más de 5 minutos. El secreto se guarda cifrado, se muestra una sola vez y se puede cambiar.
- Horarios cron con zona horaria y horario de verano, próximos disparos a la vista y opción de saltar el turno si el anterior sigue corriendo. Tras dormir se recupera solo el último turno.
- Buzón en Cloudflare (`edge/`, ADR 0008): recibe webhooks aunque el servidor duerma, los entrega cuando despierta y lo despierta solo cuando hace falta.
- Ejecución manual con datos en JSON y lista de las últimas ejecuciones.
- Pausar y reanudar un flujo: en pausa, sus disparadores no arrancan nada.
- API v1: disparadores, cambio de secreto y ejecuciones.
- Variables `EDGE_URL`, `EDGE_SECRET` y `SCHEDULE_MIN_MINUTES`.

### Cambiado

- `rotate_encryption_keys` incluye los secretos de webhook.
- Los hilos del despachador embebido arrancan junto con el servicio web.

### Corregido

- Entradas y salidas con caracteres que PostgreSQL no admite (NUL, `NaN`, sustitutos sueltos) ya no hacen fallar la ejecución.

## [0.7.0] - 2026-12-21

### Añadido

- Fase 7: motor de ejecución por nodos listos (ADR 0003). Cada paso corre en cuanto se resuelven sus dependencias, en paralelo con los demás.
- Condiciones en las conexiones, ramas de error, «Si falla: detener o seguir» y saltos que se propagan.
- Reintentos con espera creciente al azar (5 s a 10 min), que respetan `Retry-After` hasta 1 h y repiten la misma clave de idempotencia. Un 401 o un 404 falla sin reintentar.
- Reconciliador cada minuto: recupera pasos de procesos muertos, avisos perdidos y ejecuciones que nadie avanza; cierra las que pasan de 1 h y borra las de más de 30 días.
- Cancelar, reintentar desde el fallo reutilizando lo que salió bien, y límite de ejecuciones simultáneas por flujo.
- Despachadores intercambiables con `DISPATCHER`: Celery o embebido, para planes sin workers (ADR 0007).
- Comando `run_workflow`, con `--inline` para correr un flujo sin Celery.
- Las salidas se guardan sin secretos y hasta 64 KB; la entrada admite hasta 256 KB.

### Cambiado

- «Esperar» queda agendado y ya no ocupa un hilo mientras espera.

## [0.6.0] - 2026-12-21

### Añadido

- Fase 6: contrato de plugins (`ActionPlugin`, configuración con Pydantic, errores `TransientError`, `PermanentError`, `ConfigError` y la señal `StopBranch`) y registro con `@register_plugin`, que rechaza claves repetidas.
- 13 plugins incluidos: petición HTTP, transformar, condición, filtro, variables, esperar, enviar correo (Resend, Brevo, Postmark o SMTP), Slack, Discord, Telegram, issue de GitHub, guardar fila y buscar filas.
- Plantillas en sandbox de Jinja2 (ADR 0006): sin acceso a Python, dato inexistente = error, plantilla ≤ 8 KB, resultado ≤ 256 KB y 100 ms por campo.
- Cliente HTTP con filtro SSRF: solo destinos públicos, conexión a la IP validada, redirecciones revisadas una por una, respuesta ≤ 5 MB y 30 s. SMTP con el mismo filtro.
- Formulario de cada paso generado desde el esquema de su configuración (textos, áreas de texto, números, casillas, opciones y JSON), con errores por campo en español.
- Tablas internas por espacio: crear, ver filas, agregar, borrar; hasta 50 tablas y 10 000 filas de 16 KB. Los flujos las usan con «Guardar fila» y «Buscar filas».
- Suites SSRF y SSTI y una prueba de contrato que recorre todos los plugins.

### Cambiado

- Publicar exige que la configuración de cada paso sea válida; el borrador la sigue aceptando incompleta y muestra qué falta.
- La credencial de «Petición HTTP» es opcional.

## [0.5.0] - 2026-12-21

### Añadido

- Fase 5: flujos con borrador y versiones publicadas inmutables (ADR 0004), protegidas por triggers de PostgreSQL; nodos y aristas con llaves compuestas.
- Validador del grafo: ciclos con los pasos que lo forman (Kahn), un solo inicio, todo alcanzable y plantillas que citan solo pasos anteriores (análisis del árbol de Jinja2, sin ejecutarlas).
- Editor por formularios con el grafo en SVG generado en el servidor (capas por camino más largo, baricentro, curvas Bézier, rama de error discontinua). Un ciclo responde 400 y marca los pasos culpables.
- Historial de versiones con su grafo, y huella `definition_hash` que evita publicar dos veces lo mismo.
- API `/api/v1/workflows/` (borrador, publicar, versiones); un grafo inválido responde 400 problem+json con `problems[].nodes`.
- Ya no se puede borrar una credencial que use un paso de cualquier versión de un flujo.

## [0.4.0] - 2026-12-21

### Añadido

- Fase 4: bóveda de credenciales para 9 proveedores (HTTP con token, encabezado o usuario y contraseña; SMTP; API de correo; Slack; Discord; Telegram; GitHub). Se guardan cifradas y nadie puede volver a leerlas: solo se ven nombre, proveedor y últimos 4 caracteres.
- Cifrado con MultiFernet y el id del registro dentro del cifrado (ADR 0005); `ENCRYPTION_KEYS` admite varias llaves.
- Comandos `generate_encryption_key` y `rotate_encryption_keys` (con `--check`) y guía para rotar llaves sin perder nada.
- Redacción: los valores de una credencial en uso se reemplazan por «•••» en los logs.
- API `/api/v1/credentials/` con valores de solo escritura y nuevos alcances de token `credentials.view` y `credentials.edit`.

### Cambiado

- El secreto de la verificación en dos pasos se guarda cifrado; una migración cifra los existentes.
- `ENCRYPTION_KEYS` es obligatoria; producción rechaza las llaves públicas de desarrollo.

### Corregido

- Dependabot también ignora `django-stubs[compatible-mypy]` escrita con su extra.

## [0.3.0] - 2026-12-21

### Añadido

- Fase 3: cuentas con correo y contraseña (Argon2), límite de intentos por cuenta y por IP, y límite de altas por IP.
- Verificación en dos pasos opcional con app de autenticación (TOTP, QR generado en el servidor) y 10 códigos de respaldo de un solo uso.
- Espacios de trabajo con cuatro roles (propietario, editor, operador, lector) y política central `can()` (ADR 0011).
- Invitaciones por correo de un solo uso que vencen a los 7 días; el enlace también se muestra una vez a quien invita.
- Miembros: cambiar rol, quitar y salir, sin dejar nunca un espacio sin propietario.
- Tokens de API por espacio con alcances, limitados por el rol actual de quien los creó; API `/api/v1/token/`, `/members/` y `/audit-events/`.
- Bitácora de solo inserción, protegida con un trigger de PostgreSQL, y su pantalla con paginación.
- Pruebas de autorización que recorren cada ruta de espacio con cada rol, con una persona de otro espacio y sin sesión, incluidas pruebas de IDOR con ids de otro espacio.

### Corregido

- Dependabot ya no propone versiones incompatibles con Django 5.2 LTS (mypy 1.20+ y 2, tipos de DRF 3.17+) ni Python 3.14 en la imagen.
- En las tablas, un texto largo ya no se parte letra por letra; las fechas quedan en una línea.

## [0.2.0] - 2026-12-21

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
