# Producto

## Plataforma

Web. Uso principal en computadora: armar flujos y revisar ejecuciones pide pantalla amplia. En el teléfono solo se consultan ejecuciones y se reintentan.

## Stack

Django 5.2 con plantillas, HTMX, django-cotton y CSS propio con tokens. El grafo es SVG generado en el servidor; no hay React ni compilación de JavaScript. Ejecución con Celery en local y un despachador embebido en Render gratis; webhooks y horarios pasan por un Worker de Cloudflare.

## Propósito

Que un equipo conecte sus servicios (formularios, APIs, chat, correo, tablas) con flujos que corren solos, en orden y en paralelo cuando se puede, y que no se rompen en silencio: si algo falla, se ve dónde, por qué y se reintenta desde ahí.

**Éxito:** una persona arma su primer flujo en menos de 10 minutos, y cuando un servicio externo falla, encuentra el paso culpable y lo reintenta sin ayuda.

## Usuarios

| Usuario | Situación | Trabajo |
|---|---|---|
| Propietario | Dueño del espacio de trabajo | Invitar personas, asignar roles, rotar secretos |
| Editor | Automatiza procesos de su área | Crear flujos, credenciales y disparadores; probarlos |
| Operador | Vigila que los procesos corran | Ver fallos, reintentar, cancelar, pausar flujos |
| Lector | Necesita saber qué pasó | Consultar flujos y ejecuciones sin cambiar nada |
| Sistema externo | Envía eventos | Mandar webhooks firmados y recibir respuesta rápida |

## Glosario

| Término | Significado |
|---|---|
| Espacio de trabajo | Equipo aislado con sus miembros, flujos, credenciales y tablas. Nada cruza entre espacios |
| Flujo | Proceso automatizado, modelado como grafo acíclico dirigido (DAG) |
| Versión | Copia inmutable de un flujo al publicarlo. Cada ejecución usa una versión fija |
| Nodo | Paso del flujo; ejecuta un plugin con su configuración. Se identifica por su clave (`enviar_slack`) |
| Arista | Conexión de un nodo a otro. Puede llevar condición; si es de tipo *error*, se toma cuando el origen falla |
| Disparador | Lo que inicia una ejecución: webhook, horario cron o ejecución manual |
| Ejecución (*run*) | Una corrida concreta de una versión con sus datos de entrada |
| Paso (*step run*) | Ejecución de un nodo dentro de una corrida |
| Intento | Cada vez que se ejecuta un paso; un paso con reintentos tiene varios |
| Contexto | Datos disponibles para un nodo: la entrada del disparador y las salidas de sus ancestros |
| Plantilla | Expresión `{{ ... }}` que toma datos del contexto |
| Plugin | Tipo de acción: petición HTTP, mensaje a Slack, insertar en tabla, etc. |
| Credencial | Secreto cifrado (token, contraseña) que usa un nodo. Se puede reemplazar, nunca leer |
| Tabla | Colección de filas JSON del espacio, usable como destino u origen |
| Reintento desde el fallo | Nueva ejecución que reutiliza las salidas de los pasos que ya funcionaron |
| Buzón del borde | Worker de Cloudflare que recibe webhooks mientras el servidor duerme |

## Historias de usuario

Formato: *Como … quiero … para …*. Criterios de aceptación en lista. La fase indica cuándo se entrega (ver PLAN.md §11).

### Identidad y espacios (fase 3)

1. **Como** propietario **quiero** invitar a alguien con un rol **para** que trabaje en el espacio sin darle más poder del necesario.
   - La invitación caduca a los 7 días y solo sirve una vez.
   - Un editor no puede cambiar roles ni borrar el espacio.
2. **Como** persona de un espacio **quiero** que nadie de otro espacio vea mis flujos **para** confiar en la plataforma.
   - Pedir un recurso de otro espacio responde 404, no 403 (no revela que existe).

### Credenciales (fase 4)

3. **Como** editor **quiero** guardar un token de Slack **para** usarlo en mis nodos sin pegarlo cada vez.
   - Tras guardarlo solo se ve el nombre, el proveedor y los últimos 4 caracteres.
   - El valor nunca aparece en la API, el HTML, los logs ni las salidas de paso.
4. **Como** propietario **quiero** rotar la llave maestra **para** responder a una fuga sin perder credenciales.

### Flujos (fases 5 y 6)

5. **Como** editor **quiero** añadir nodos y conectarlos con formularios **para** armar un flujo sin escribir código.
   - Cada plugin muestra un formulario generado de su esquema, con ayuda y validación.
   - El grafo se redibuja en SVG al guardar.
6. **Como** editor **quiero** que el sistema rechace un flujo con ciclos **para** no crear bucles infinitos.
   - El error nombra los nodos del ciclo; por API responde 400.
7. **Como** editor **quiero** usar `{{ nodes.obtener_usuario.output.email }}` **para** pasar datos entre pasos.
   - Si el nodo citado no corre antes, la publicación falla con un mensaje claro.
8. **Como** editor **quiero** publicar cambios sin afectar ejecuciones en curso **para** editar con tranquilidad.

### Ejecución (fase 7)

9. **Como** operador **quiero** que los pasos independientes corran en paralelo **para** que el flujo termine antes.
10. **Como** operador **quiero** que un 429 o 503 se reintente solo con espera creciente **para** no atender fallos pasajeros.
    - Un 401 falla de inmediato y lo dice.
11. **Como** operador **quiero** reintentar desde el paso que falló **para** no repetir acciones que ya ocurrieron.
12. **Como** operador **quiero** cancelar una ejecución y pausar un flujo **para** frenar un problema.

### Disparadores (fase 8)

13. **Como** sistema externo **quiero** enviar un webhook y recibir respuesta en menos de un segundo **aunque** el servidor esté dormido.
14. **Como** editor **quiero** programar un flujo «cada lunes a las 9:00, hora de Ciudad de México» **para** reportes semanales.
    - Respeta zona horaria; si el servidor durmió, corre solo el último disparo perdido.
15. **Como** editor **quiero** que un webhook repetido o con firma vencida se descarte **para** evitar duplicados y ataques.

### Observabilidad (fase 9)

16. **Como** operador **quiero** ver el grafo de una ejecución con colores en vivo **para** saber en qué va.
    - Verde completado, ámbar en curso, rojo fallido, gris pendiente o saltado; cada estado con ícono y texto.
17. **Como** operador **quiero** abrir un paso y ver entrada, salida, intentos y error **para** diagnosticar.
18. **Como** propietario **quiero** una bitácora de quién cambió qué **para** auditar.

## Principios de diseño

- Claridad antes que espectáculo: el estado de cada paso se entiende en un vistazo.
- Ningún fallo en silencio: todo error tiene lugar visible y acción siguiente.
- Seguro por defecto: secretos ocultos, red interna bloqueada, firmas obligatorias.
- Accesible: WCAG 2.2 AA; el color nunca es la única señal.

## Fuera de alcance (1.0)

Código arbitrario del usuario, nodos de IA, editor de arrastrar y soltar, OAuth con Google, bucles, facturación.
