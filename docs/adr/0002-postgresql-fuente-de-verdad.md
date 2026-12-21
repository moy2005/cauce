# 0002. PostgreSQL como fuente de verdad del motor

**Estado:** aceptada · **Fecha:** 2026-12-20

## Contexto

En el plan gratuito el servicio se duerme y puede reiniciarse en cualquier momento; Redis gratuito no persiste. Celery entrega mensajes *al menos una vez*: puede repetir o, si el broker se pierde, olvidar tareas. Un orquestador no puede perder ejecuciones.

## Decisión

El estado de cada ejecución y cada paso vive en PostgreSQL (`run`, `step_run`, `step_attempt`). La cola solo avisa «hay un paso listo».

- Los pasos se crean en la misma transacción que la ejecución y se encolan con `transaction.on_commit`.
- Los workers toman pasos con arrendamiento (`lease_until`) y `SELECT ... FOR UPDATE SKIP LOCKED`.
- Un reconciliador reencola pasos con arrendamiento vencido.
- Los plugins reciben una clave de idempotencia estable (`run_id:node_key`).

## Alternativas

- **Estado solo en Celery** (resultados en Redis): se pierde al reiniciar.
- **Motor de workflows externo** (Temporal, Airflow): resuelve esto, pero oculta justo lo que el proyecto quiere demostrar y no cabe en el plan gratuito.

## Consecuencias

- Ninguna ejecución se pierde por reinicios o mensajes perdidos.
- Entrega *al menos una vez* por paso, documentada; los destinos deben tolerar duplicados con la clave de idempotencia.
- Más escrituras en la base; con 1 GB en Neon gratuito hay retención de 30 días y salidas truncadas a 64 KB.
- Permite el despachador embebido (ADR 0007): la base ya es la cola.
