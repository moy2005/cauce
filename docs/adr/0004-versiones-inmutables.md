# 0004. Versiones de flujo inmutables, con un solo borrador

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

Un flujo cambia mientras hay ejecuciones en curso. Si una ejecución leyera el grafo vigente en cada paso, un cambio a mitad de camino podría saltarse pasos, citar un paso que ya no existe o mezclar dos versiones. También hace falta poder responder «¿qué corrió exactamente el martes?».

## Decisión

- Cada flujo tiene **a lo sumo un borrador** (versión sin `published_at`) y sus **versiones publicadas**, numeradas 1, 2, 3… Editar siempre toca el borrador; si no hay, se crea copiando la versión publicada.
- **Publicar** congela el borrador: recibe número, fecha, autor y `definition_hash` (SHA-256 del JSON canónico de nodos y aristas, sin importar el orden). Si la huella es igual a la de la versión actual, no se publica (409 `nothing_to_publish`).
- Solo se publica lo que se puede ejecutar: un inicio, todo alcanzable desde él, sin ciclos y con plantillas que citan solo pasos anteriores. Un ciclo ya se rechaza al guardar el borrador, con los nodos que lo forman.
- La inmutabilidad la impone **PostgreSQL**, no solo el código: triggers rechazan `UPDATE` de una versión publicada y `INSERT`/`UPDATE` de sus nodos y aristas. Borrar sí se permite, porque es lo que ocurre al borrar el flujo o el espacio.
- Nodos y aristas tienen **llave compuesta** (`version_id, key`) y las aristas apuntan a sus nodos con llaves foráneas compuestas, creadas en SQL porque el ORM aún no las modela. Renombrar un paso del borrador arrastra sus aristas.
- Las ejecuciones (fase 7) guardan el id de la versión con la que empezaron.
- Un paso apunta a su credencial con `ON DELETE RESTRICT`: no se puede borrar una credencial que use cualquier versión, incluida una antigua, porque esa versión podría volver a correr.

## Alternativas

- **Guardar la definición como un JSON por versión:** más simple, pero pierde las restricciones relacionales (claves únicas, aristas que apuntan a nodos reales, credenciales existentes).
- **Historial por eventos (cada cambio como evento):** reconstruir una versión exige reproducir todo; demasiado para el alcance.
- **Varios borradores por flujo:** útil en equipos grandes, pero obliga a resolver conflictos de edición; queda fuera.

## Consecuencias

- Una ejecución en curso nunca ve cambios: su versión no puede cambiar.
- Cada publicación duplica nodos y aristas; con el tope de 100 pasos por flujo, el costo es pequeño.
- Una credencial usada por una versión antigua no se puede borrar hasta borrar ese flujo; para cambiar su valor se reemplaza (fase 4).
- Las pruebas de integración comprueban los triggers directamente con SQL.
