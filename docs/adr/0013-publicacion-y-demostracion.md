# 0013. Publicación sin costo y demostración sin cuenta

**Estado:** aceptada (fase 11)

## Contexto

Cauce se publica en Render, Neon y Cloudflare sin pagar. Render gratuito no ofrece un paso previo al despliegue para las migraciones ni trabajadores en segundo plano, y arranca con 0.1 de CPU. Además, quien evalúa el proyecto debe poder probarlo en pocos minutos.

## Decisión

1. **GitHub Actions publica.** Con todas las pruebas en verde en `main`: aplica las migraciones, pide el despliegue a Render y espera a que `/health/live` muestre el cambio nuevo. Render no publica por su cuenta.
2. **Dos usuarios de base, también en línea.** Las migraciones usan `cauce_migrator`, guardado solo en GitHub. El servicio web usa `cauce_app`, que no puede crear ni borrar tablas. Migrar al arrancar habría puesto el usuario poderoso en el servidor y alargado cada despertar.
3. **Un programa prepara todo** (`infra/despliegue/preparar.py`): crea usuarios, permisos, llaves, D1 y el Worker, y deja los valores para Render en un archivo que no se sube.
4. **La demostración crea un espacio por visita** y lo borra a las 24 horas con su cuenta. Un espacio común se habría llenado de lo que dejen otras personas. Usa los mismos límites por IP y la misma casilla de Turnstile que el registro, y no puede enviar invitaciones.

## Consecuencias

- Las migraciones corren con la versión anterior todavía atendiendo: deben ser compatibles con ella (primero agregar; quitar en una versión posterior).
- La primera visita tras 15 minutos sin uso espera cerca de un minuto.
- Las 750 horas gratis de Render son por cuenta y se comparten con otros proyectos.
- El Worker se publica a mano; cambia muy poco.
