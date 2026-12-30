# Modelo de amenazas

Revisado el 22/12/2026, al cerrar la fase 10. Se revisa de nuevo cuando un cambio abra una entrada nueva (otro tipo de paso, otro proveedor, otra forma de iniciar sesión).

## Qué se protege

1. **Credenciales de terceros** (Slack, SMTP, tokens de API): lo más valioso, porque dan acceso fuera de Cauce.
2. **Datos de cada espacio:** flujos, salidas de los pasos, tablas y bitácora.
3. **La red donde corre Cauce:** un flujo hace peticiones HTTP a donde diga su autor.
4. **La disponibilidad:** un servidor pequeño y gratuito, compartido por todos los espacios.

## Quién podría atacar

| Actor | Qué puede hacer de entrada |
|---|---|
| Visitante sin cuenta | Registro, inicio de sesión, `/h/<id>`, `/edge/wake`, `/health/*` |
| Persona con cuenta | Lo anterior y sus propios espacios, incluidos plantillas y peticiones HTTP |
| Miembro con rol menor | Ver su espacio e intentar acciones de otro rol |
| Quien roba una sesión o un token | Actuar como esa persona hasta que venza o se revoque |
| Servicio externo malicioso | Contestar a un paso HTTP con lo que quiera |

## Amenazas y controles

| Amenaza | Control | Dónde se prueba |
|---|---|---|
| Un flujo llama a la red interna (SSRF) | Solo `http/https`, se valida la IP y se conecta a esa misma IP, cada redirección se revalida (3 como máximo), 5 MB por respuesta | `tests/unit/plugins` |
| Una plantilla ejecuta código (SSTI) | Sandbox inmutable de Jinja2, filtros en lista blanca, topes de tamaño | `tests/unit/templating` |
| Robo de credenciales de la base | Cifrado con llaves fuera de la base; el id va dentro del cifrado; nunca se devuelven | `tests/integration/vault` |
| Un secreto aparece en salidas, errores o logs | Se tapa en todo lo que se guarda o se escribe | prueba del valor «canario» |
| Leer o cambiar algo de otro espacio (IDOR) | Toda consulta filtra por espacio; a quien no es miembro se le responde 404 | `test_authorization.py`: cada ruta con cada rol |
| Webhook falso, viejo o repetido | HMAC con hora, 5 minutos de tolerancia, id de evento único | `tests/integration/triggers` |
| Adivinar contraseñas o códigos | Argon2; 5 fallos por cuenta y 20 por IP cada 15 minutos; también dentro de una sesión abierta | `tests/integration/identity` |
| Falsificar la IP para saltarse esos límites | La IP sale de la conexión o de `CLIENT_IP_HEADER`, que solo escribe el proxy | `test_security_headers.py` |
| Registros automáticos | Cloudflare Turnstile y 5 registros por IP cada hora | `tests/integration/identity` |
| Robar una cuenta con «Olvidé mi contraseña» | Enlace firmado de 1 hora y un uso; código de 6 dígitos ligado al navegador que lo pidió, 15 minutos, 5 intentos y 15 fallos al día por correo; misma respuesta exista o no la cuenta; el segundo factor se sigue pidiendo; aviso por correo al cambiarla | `identity/test_recovery.py` |
| Usar a Cauce para llenar buzones ajenos | 5 correos por dirección y 10 por IP cada hora; solo invita quien confirmó su correo; la demostración no envía | `test_recovery.py`, `demo/test_demo.py` |
| Abusar de la demostración sin cuenta | Un espacio aislado por visita, mismos límites y casilla que el registro, borrado a las 24 horas | `demo/test_demo.py` |
| Código ajeno en la página (XSS) | Autoescape y una CSP sin scripts ni estilos en línea | `test_security_headers.py`, `test_extreme_data.py` |
| Acciones desde otro sitio (CSRF, clickjacking) | Token de Django, cookies `Secure`, `HttpOnly` y `SameSite`, `frame-ancestors 'none'` | escaneo de ZAP |
| Agotar el servidor | 100 pasos por flujo, 200 flujos por espacio, 20 espacios por persona, 5 ejecuciones a la vez por flujo, 300 peticiones por minuto y token, `RUNS_PER_DAY`, 256 KB por webhook | `test_limits.py`, prueba de carga |
| Dependencia comprometida | Versiones con hash, pip-audit, Dependabot, gitleaks, acciones de GitHub fijadas por SHA | CI |
| Negar una acción | Bitácora que la base no deja modificar ni borrar | `tests/integration/workspaces` |
| Pérdida de la base | [Respaldo y restauración](../operacion/respaldo-y-restauracion.md) probados | `correr.py respaldo`, cada noche |

## Qué encontró la revisión de la fase 10

Todo quedó corregido, con una prueba que lo vigila.

| Hallazgo | Riesgo | Corrección |
|---|---|---|
| Uvicorn confiaba en cualquier `X-Forwarded-For`: bastaba cambiar esa cabecera para tener intentos de contraseña ilimitados | Alto | Se ignora; la IP viene de una cabecera que solo escribe el proxy |
| Con una sesión robada se podía probar la contraseña sin límite desde *Cuenta* | Medio | 5 fallos cada 15 minutos |
| El servicio web abría una conexión a PostgreSQL por petición y no la soltaba: el tráfico normal podía agotarlas y tirar el servicio | Medio | Grupo de 10 conexiones compartidas |
| No había tope de peticiones por token ni de ejecuciones por día | Medio | Límites por token, por día, de flujos y de espacios |
| Tras restaurar una copia, los pasos a medias podían repetir llamadas viejas | Medio | Primero se vencen las ejecuciones viejas |
| Dos cambios simultáneos sobre lo mismo (borrar y editar, por ejemplo) terminaban en error 500; lo encontró ZAP | Bajo | La petición que pierde recibe 404 o 409 con una explicación |
| Un carácter nulo en un formulario, en la API o en la dirección de un webhook daba error 500; lo encontró ZAP | Bajo | 400 con una explicación, o 404 |
| Las sesiones vencidas nunca se borraban | Bajo | Se borran cada minuto, por tandas |

## Riesgos que se aceptan

- **Una llave robada junto con la base** descifra las credenciales. Por eso las copias y las llaves se guardan en lugares distintos.
- **Bloqueo de una cuenta a propósito:** quien falle 5 veces con un correo ajeno le impide entrar 15 minutos. Es el precio de frenar ataques desde muchas direcciones.
- **El registro dice si un correo ya existe.** Avisar solo por correo dejaría sin respuesta a quien se equivoca cuando el correo no está configurado; Turnstile y el límite por IP frenan que se consulte en masa.
- **Los límites por token se cuentan en la memoria del proceso.** Con un solo proceso web, como en Render, son exactos; con varios, cada uno lleva su cuenta.
- **No hay tope de ejecuciones simultáneas por espacio**, solo por flujo y por día. Un espacio puede ocupar a los workers un rato; `RUNS_PER_DAY` acota cuánto.
- **Las tablas de un espacio** pueden sumar hasta 50 × 10,000 filas de 16 KB, más de lo que cabe en Neon gratuito.
- **Un paso puede repetirse** si el proceso muere justo después de llamar al servicio externo. Se envía una clave de idempotencia para que el otro lado lo descarte.

## Escaneos

| Herramienta | Cuándo | Falla con |
|---|---|---|
| Ruff (reglas de Bandit) y Semgrep | Cada PR | Cualquier hallazgo |
| pip-audit y gitleaks | Cada PR | Cualquier hallazgo |
| OWASP ZAP, activo: con sesión iniciada y, aparte, las páginas públicas | Cada noche | Riesgo medio o alto, o cualquier error 500 |

Cinco reglas de Semgrep están apagadas en CI porque no entienden este proyecto (por ejemplo, toman `{{ attrs }}` de django-cotton, que ya sale escapado, por un atributo sin comillas). Las excepciones puntuales llevan su motivo junto al código.

Para repetirlo en local:

```
uv run python infra/pruebas/correr.py subir
uv run python infra/pruebas/correr.py zap
uv run python infra/pruebas/correr.py zap-publico
uv run python infra/pruebas/correr.py bajar
```
