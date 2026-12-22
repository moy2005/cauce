# 0012. Límites de uso, origen de las visitas y conexiones compartidas

**Estado:** aceptada (fase 10)

## Contexto

Cauce se publica en un servidor pequeño y gratuito, abierto a cualquiera que se registre. La revisión de seguridad y la prueba de carga mostraron tres huecos: los límites por IP se podían burlar, faltaban topes prometidos en el plan, y el servicio web agotaba las conexiones de PostgreSQL.

## Decisión

1. **La IP de quien visita** sale de la conexión, o de la cabecera que indique `CLIENT_IP_HEADER`. `X-Forwarded-For` no se acepta ni configurándola: cualquiera puede escribir su primer valor. Si la cabecera falta, todas las visitas comparten el límite del proxy: molesta, pero no abre la puerta.
2. **Los límites se cuentan donde ya está el dato:** intentos de contraseña en la bitácora, ejecuciones del día en su tabla, peticiones por token en la memoria del proceso. Así no hace falta Redis, que no existe en el plan gratuito.
3. **Cuota por día y no concurrencia por espacio.** El límite de simultáneas sigue siendo por flujo. Contar además por espacio obligaría a bloquear una fila común en cada paso, y la cuota diaria ya acota el abuso.
4. **El servicio web comparte 10 conexiones** (`psycopg_pool`). Con ASGI cada petición corre en un hilo nuevo, así que las conexiones persistentes de Django nunca se reutilizan. Celery y los comandos siguen con una por proceso.
5. **CSP sin nada en línea,** armada por un middleware propio de unas 60 líneas. Django 5.2 aún no la trae; al pasar a la versión 6 se puede reemplazar por la suya.

## Consecuencias

- Al publicar hay que comprobar que `CF-Connecting-IP` llega y que nadie de fuera puede escribirla.
- Con más de un proceso web, el límite por token se multiplica por el número de procesos.
- Si las 10 conexiones están ocupadas, una petición espera hasta 10 segundos en vez de fallar.
