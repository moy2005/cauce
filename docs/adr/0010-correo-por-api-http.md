# 0010. Correo del sistema por API HTTP

**Estado:** aceptada (fase 11)

## Contexto

Cauce envía pocos correos propios: invitaciones, recuperar la contraseña y confirmar la dirección. Render gratuito bloquea los puertos de salida 25, 465 y 587, así que SMTP no funciona ahí. En local, Mailpit solo entiende SMTP.

## Decisión

1. **Un backend de correo de Django por HTTP** (`shared/infrastructure/mail.py`) para Brevo, Resend o Postmark, elegido con `EMAIL_API_SERVICE` y `EMAIL_API_KEY`. Para Brevo bastan `BREVO_API_KEY`, `BREVO_FROM_EMAIL` y `BREVO_FROM_NAME`. En local sigue SMTP con Mailpit. El resto del código no nota la diferencia.
2. **La misma función arma la petición** para el sistema y para el paso «Enviar correo» de los flujos (`shared/domain/mail.py`). El paso conserva su cliente seguro, sus reintentos y su credencial cifrada.
3. **Se envía en un hilo aparte.** La página tarda lo mismo exista o no la cuenta, y un servicio de correo caído no se vuelve un error para quien visita. El fallo queda en los registros sin el destinatario.
4. **Los enlaces van firmados, no guardados.** El de contraseña dura 1 hora e incluye en su firma la contraseña anterior: deja de servir al usarse. El de verificación dura 3 días, y abrirlo solo muestra un botón, porque los filtros de correo visitan los enlaces por su cuenta.
5. **Cada correo lleva además un código de 6 dígitos** para escribirlo en la página que lo pidió. Vive 15 minutos, admite 5 intentos y solo sirve en ese navegador; se guarda su HMAC, no el código. Con 15 fallos en un día, ese correo deja de aceptar códigos y queda el botón. Un correo sin cuenta recibe las mismas respuestas.
6. **Sin correo configurado,** Cauce funciona: no ofrece recuperar la contraseña y las invitaciones se comparten copiando el enlace.

## Consecuencias

- Solo puede invitar quien confirmó su correo. Así nadie usa a Cauce para escribir a desconocidos.
- Cambiar la contraseña por correo no quita el segundo factor: se sigue pidiendo.
- Un correo que falla no se reintenta; la persona pide otro código. El motivo del último fallo se ve en `/health/ready`, sin datos personales. Con el volumen esperado no vale la pena una cola.
- Se sugiere Brevo: 300 correos al día gratis. Resend exige un dominio propio para escribir a otras personas.
