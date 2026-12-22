# 0008. Buzón de webhooks en Cloudflare y despertar inteligente

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

En el plan gratuito de Render el servicio duerme a los 15 minutos sin uso y tarda cerca de un minuto en arrancar. Quien envía un webhook no espera tanto, y un horario no se dispara si nadie está despierto. Mantenerlo siempre despierto gastaría unas 744 de las 750 horas mensuales, que además se comparten con otros proyectos de la misma cuenta.

## Decisión

**Un Worker de Cloudflare recibe por Django** (`edge/`). Guarda el webhook en D1, contesta `202` y lo entrega enseguida. Si Django no contesta, reintenta cada 1, 2, 4… hasta 60 minutos, durante 24 horas.

- El Worker **no conoce los secretos** de los webhooks: siguen cifrados en Django, que es quien comprueba la firma. El Worker solo filtra por dirección conocida, tamaño (256 KB) y cantidad guardada (500 por dirección, 200 MB en total).
- Da por entregado un webhook solo si la respuesta trae la cabecera `x-cauce`. Un 404 de Render mientras arranca no lo borra.
- Django y el Worker comparten `EDGE_SECRET`. Cada mensaje firma su propósito, la hora y todo su contenido, incluida la hora de llegada original: por eso un webhook que esperó horas en el buzón no cuenta como vencido.

**Despertar solo cuando hace falta.** Mientras está despierto, Django le deja dicho al Worker (`PUT /state`) la hora en que hará falta y las direcciones válidas. La hora es la menor entre el próximo horario y el próximo reintento o espera del motor. El cron del Worker corre cada minuto, pero solo llama a `POST /edge/wake` si llegó esa hora o hay webhooks guardados. Django contesta con la hora siguiente.

**Firma con el estándar [Standard Webhooks](https://www.standardwebhooks.com/)** (`id.fecha.cuerpo`, HMAC-SHA256). El plan decía `fecha.cuerpo`, pero así el id del evento quedaría sin firmar: con un mensaje capturado bastaba cambiar el id para repetirlo. Además, hay bibliotecas para muchos lenguajes. Hay un segundo modo para GitHub, que firma solo el cuerpo; ahí los repetidos se reconocen por la huella del cuerpo.

## Alternativas

- **Ping cada pocos minutos:** simple, pero gasta casi todas las horas gratuitas.
- **Comprobar la firma en el Worker:** obligaría a copiar los secretos fuera de la bóveda.
- **Cloudflare Queues o KV:** KV solo permite 1,000 escrituras diarias en el plan gratuito; D1 alcanza y permite consultar y borrar por lotes.

## Consecuencias

- Un webhook aceptado por el buzón puede ser rechazado después por Django (firma inválida). Quien envía recibe `202` igual; el rechazo se ve en la página del disparador.
- El orden de entrega no está garantizado.
- Un webhook nuevo, o de un flujo recién publicado, puede tardar hasta un minuto en ser conocido por el buzón. Mientras tanto contesta 404.
- Los horarios y webhooks se retrasan 1 o 2 minutos si el servicio dormía.
- Cada disparo despierta el servicio unos 15 minutos. `SCHEDULE_MIN_MINUTES` limita qué tan seguido puede repetirse un horario; en Render gratis conviene 60.
- En local no hace falta: sin `EDGE_URL`, los webhooks llegan directo a Django.
