# 0007. Despachador embebido en el plan gratuito

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

El motor necesita correr pasos fuera de la petición web, reintentarlos más tarde y pasar el reconciliador cada minuto. En local eso lo hacen los workers de Celery, Beat y Redis. Render no ofrece workers en su plan gratuito, y Cauce solo se publica en planes gratuitos.

## Decisión

El motor depende del puerto `Dispatcher` (`dispatch`, `dispatch_later`), no de Celery. La variable `DISPATCHER` elige la implementación:

| Valor | Implementación | Dónde |
|---|---|---|
| `celery` | `group` para los pasos listos, `countdown` para los reintentos, Beat para el reconciliador | Docker Compose o un plan de pago |
| `embedded` | 2 hilos dentro del servicio web y una agenda en memoria para reintentos, esperas y el reconciliador | Render gratis |

Una tercera, `InlineDispatcher`, corre todo en el mismo proceso y en orden. La usan las pruebas y `run_workflow --inline`.

Ningún despachador guarda estado: solo avisa. Lo que hay que correr, y cuándo, está en PostgreSQL ([ADR 0002](0002-postgresql-fuente-de-verdad.md)). Un aviso perdido lo recupera el reconciliador y uno repetido no tiene efecto, porque tomar un paso es un `UPDATE` condicionado.

«Esperar» no ocupa un hilo. El paso queda en `waiting` con su hora de regreso y el despachador lo retoma. Con solo 2 hilos, dos esperas de 15 minutos dejarían parado todo lo demás.

## Alternativas

- **Correr los pasos dentro de la petición web:** quien dispara esperaría a que termine el flujo, y los reintentos no caben en una petición.
- **`celery worker` como subproceso del servicio web:** necesita Redis y memoria que el plan gratuito no da.
- **Cola en PostgreSQL con otra librería (Procrastinate, django-tasks):** otra dependencia para algo que el motor ya guarda en sus tablas.

## Consecuencias

- Pasar a workers reales es cambiar una variable, no código.
- Los pasos comparten CPU y memoria con las peticiones web; por eso son 2 hilos.
- Si Render duerme el servicio, los pasos pendientes esperan a que despierte. El buzón de Cloudflare lo despierta y llama al reconciliador ([ADR 0008](0008-buzon-en-cloudflare.md)).
- Desde la fase 8, los hilos arrancan junto con el servicio web y reconcilian de inmediato.
