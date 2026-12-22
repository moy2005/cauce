# Prueba de carga

```
uv run python infra/pruebas/correr.py subir
uv run python infra/pruebas/correr.py carga
```

Usa la imagen de producción con Celery (8 procesos) y PostgreSQL en Docker. Todo entra por HTTP con webhooks firmados. Cada flujo tiene 10 pasos: tres ramas en paralelo, una unión y una fila guardada en una tabla.

## Qué exige

- 50 ejecuciones simultáneas de 10 pasos: todas completadas.
- Ni una ejecución ni una fila de más o de menos.
- Aceptar un webhook en menos de 300 ms (p95) a ritmo normal.
- El servicio web no pasa de 10 conexiones a PostgreSQL.

## Resultado del 22/12/2026

Equipo de desarrollo con Windows y Docker Desktop (16 hilos, 8 GB para Docker), con otros proyectos corriendo a la vez.

| Medida | Resultado |
|---|---|
| Aceptar un webhook, uno tras otro | p50 109 ms, p95 152 ms |
| 50 ejecuciones a la vez | todas completadas en 12.6 s |
| Aceptar 50 webhooks en el mismo instante | p50 2.6 s, p95 4.1 s |
| Aceptar 200 webhooks con el motor a tope | p50 256 ms, p95 372 ms |
| Total | 311 ejecuciones y 311 filas |
| Conexiones del servicio web | 10 |

Con 50 webhooks en el mismo instante la espera sube a segundos, porque un solo proceso web los atiende por turnos; ninguno se pierde. En la publicación gratuita los recibe antes el buzón de Cloudflare, que los entrega de a poco.

La primera corrida encontró un problema que las demás pruebas no veían: cada petición abría su propia conexión a PostgreSQL y no la soltaba. Al compartirlas, aceptar un webhook bajo carga pasó de 443 a unos 250 ms.

Es un script propio y no Locust porque además de lanzar peticiones debe firmarlas y comprobar en la base que no falte ni sobre ninguna ejecución.
