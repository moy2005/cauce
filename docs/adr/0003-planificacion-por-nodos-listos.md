# 0003. Planificación por nodos listos en lugar de canvas fijo

**Estado:** aceptada · **Fecha:** 2026-12-20

## Contexto

La propuesta original recorre el DAG «nivel por nivel» armando de antemano un `chain` de `group` con Celery Canvas. Con eso:

- Un nodo rápido espera a que termine el más lento de su nivel.
- Las condiciones en aristas y las ramas de error cambian el camino durante la ejecución; un canvas fijo no lo expresa bien.
- Reanudar tras un reinicio o reintentar desde un fallo obliga a reconstruir el canvas a mitad de camino.

## Decisión

Cada paso guarda `remaining_deps` (aristas entrantes pendientes). Al terminar un paso:

1. Se evalúa la condición de cada arista saliente.
2. Si se cumple, `UPDATE ... SET remaining_deps = remaining_deps - 1 RETURNING` en el destino.
3. Si no, la arista queda no tomada; un nodo con todas sus aristas resueltas y ninguna tomada pasa a `skipped` y el salto se propaga.
4. Todos los pasos con `remaining_deps = 0` se despachan juntos; en Celery con `group`.

El orden topológico (algoritmo de Kahn) se usa al **publicar** para validar que no haya ciclos y para dibujar el grafo, no para ejecutar.

### Ajuste al implementarlo (fase 7, 2026-12-21)

Con un solo contador que baja únicamente al tomar la arista no se distingue «falta resolver» de «se resolvió y no se tomó». Cada paso guarda dos:

- `remaining_deps`: aristas entrantes por resolver. Baja siempre, se tome o no la arista.
- `taken_deps`: cuántas se tomaron.

Con `remaining_deps = 0`, el paso corre si `taken_deps > 0`; si no, se salta y el salto se propaga. Una unión corre con una sola arista tomada.

## Alternativas

- **Canvas por niveles** (propuesta original): más simple de explicar, peor paralelismo y sin reanudación limpia.
- **Un solo canvas con `chord` por cada unión:** expresa dependencias, pero no condiciones ni ramas de error, y se rompe si el broker pierde un mensaje.

## Consecuencias

- Paralelismo máximo: cada nodo corre en cuanto puede.
- Condiciones, ramas de error, cancelación y reintento desde el fallo se resuelven con el mismo mecanismo.
- Celery se sigue usando (`group` para despachar nodos listos, `retry` diferido con backoff), pero el orden lo decide el motor.
- Requiere pruebas de concurrencia: dos padres que terminan a la vez no deben liberar dos veces al hijo (lo garantiza el `UPDATE` atómico).
- Quien cambia varios pasos bloquea antes la ejecución. Sin ese orden único, dos padres que comparten hijos en distinto orden se interbloquean.
- El cupo de ejecuciones simultáneas se cuenta bajo un candado por flujo (`pg_advisory_xact_lock`).
