# Publicar Cauce sin costo

Render (aplicación), Neon (base de datos) y Cloudflare (buzón de webhooks). Ninguno pide tarjeta para lo que se usa aquí. La primera vez toma unos 30 minutos; después, cada cambio en `main` se publica solo.

Límites comprobados el 22/12/2026: Render, 750 horas al mes por cuenta y se duerme a los 15 minutos sin visitas; Neon, 1 GB y 100 horas de cómputo al mes por proyecto; Cloudflare, 100,000 peticiones al día y 5 crons por cuenta.

## 1. Base de datos (Neon)

1. En [console.neon.tech](https://console.neon.tech), crea un proyecto: nombre `cauce`, PostgreSQL 17, región **AWS US East (Ohio)**.
2. En *Connect*, apaga **Connection pooling** y copia la dirección.
3. En tu equipo, dentro de la carpeta del proyecto:

   ```
   uv run python infra/despliegue/preparar.py base
   ```

   Con la dirección copiada, presiona Enter cuando la pida: en Windows la lee del portapapeles y no la muestra. En otros sistemas, pégala. Crea los dos usuarios, las tablas y las llaves, guarda en GitHub el usuario de migraciones y deja en `.env.render` lo que necesita Render.

> Copia `ENCRYPTION_KEYS` de `.env.render` a tu gestor de contraseñas. Sin esa llave, ni un respaldo permite recuperar las credenciales guardadas.

## 2. Buzón (Cloudflare)

1. En [dash.cloudflare.com](https://dash.cloudflare.com), abre *Workers & Pages* una vez, para que la cuenta tenga su dirección `workers.dev`.
2. En tu equipo:

   ```
   cd edge
   npx wrangler login --scopes account:read user:read workers:write workers_scripts:write d1:write
   cd ..
   uv run python infra/despliegue/preparar.py buzon
   ```

   Esos permisos bastan; sin la lista, Wrangler pide también facturación y correo. Hay 2 minutos para autorizar en el navegador.

   Crea la base D1, publica el Worker con su secreto y agrega `EDGE_URL` a `.env.render`.

## 3. Aplicación (Render)

1. En [dashboard.render.com](https://dashboard.render.com): *New → Web Service* y elige el repositorio.
2. Lenguaje **Docker**, rama `main`, región **Ohio**, plan **Free**. *Dockerfile target* no hace falta: la última etapa es la de producción.
3. En *Environment Variables*, *Add from .env*: pega el contenido de `.env.render`.
4. En *Advanced*: *Health Check Path* `/health/live` y *Auto-Deploy* en **Off** (publica GitHub, después de las pruebas).
5. *Deploy Web Service*. Render pone su dirección sola; no hay que escribirla. Cópiala de la parte de arriba del servicio: si el nombre ya estaba ocupado, termina en unas letras más (`cauce-ab12.onrender.com`), y la dirección sin ellas es de otra persona.

## 4. Unir las piezas

1. Abre la dirección y comprueba que salga la portada de Cauce. En `edge/wrangler.jsonc`, ponla en `ORIGIN_URL` (sin `/` al final) y corre otra vez `preparar.py buzon`.
2. En Render, *Settings → Deploy Hook*: copia la dirección. En tu equipo, `gh secret set RENDER_DEPLOY_HOOK` y pégala. En Windows, donde ahí tampoco sirve Ctrl+V, se toma del portapapeles: `powershell -c "Get-Clipboard | gh secret set RENDER_DEPLOY_HOOK"`.
3. `gh variable set APP_URL --body https://tu-servicio.onrender.com`. Desde aquí, cada cambio en `main` se publica solo.

## 5. Correo y Turnstile (opcionales)

Sin correo no hay «¿Olvidaste tu contraseña?» y las invitaciones se comparten copiando el enlace. Sin Turnstile, el registro solo se limita por IP.

- **Brevo** ([app.brevo.com](https://app.brevo.com), 300 correos al día): crea una llave de API, verifica tu correo como remitente y, en *Security → Authorized IPs*, desactiva el bloqueo de IP desconocidas, porque la de Render cambia. En Render: `BREVO_API_KEY`, `BREVO_FROM_EMAIL` (tu correo verificado) y `BREVO_FROM_NAME` (el nombre que se ve; si falta, «Cauce»).
- **Turnstile** (Cloudflare → *Turnstile → Add widget*, con el dominio de Render): `TURNSTILE_SITE_KEY` y `TURNSTILE_SECRET_KEY`.

Si un correo no llega, abre `/health/ready`: `mail` dice si el último falló y por qué.

- `401 (unauthorized)`: la clave no es correcta o Brevo bloqueó la IP.
- `400 (invalid_parameter)`: el remitente no está verificado.
- `ok`: Brevo lo aceptó. Búscalo en *Transactional → Logs*, en correo no deseado, o revisa que exista una cuenta con ese correo.

## Comprobar

```
uv run python infra/despliegue/comprobar.py https://tu-servicio.onrender.com
```

Revisa salud, versión, cabeceras de seguridad, que la IP de quien visita no se pueda falsificar, y recorre la demostración completa. Después crea un webhook, espera 15 minutos a que Render se duerma y envíalo: debe aparecer en *Ejecuciones* en 1 o 2 minutos.

## Si algo sale mal

- **Volver atrás:** en Render, *Events → Rollback*. Las migraciones son compatibles con la versión anterior.
- **Sin horas en Render:** el servicio se suspende hasta el mes siguiente. Las horas se comparten con tus otros servicios gratuitos.
- **Respaldos:** [respaldo-y-restauracion.md](respaldo-y-restauracion.md).
