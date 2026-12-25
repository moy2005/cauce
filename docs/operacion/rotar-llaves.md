# Rotar las llaves de cifrado

Hazlo si una llave pudo filtrarse, si alguien con acceso a ella deja el equipo, o una vez al año. Las credenciales siguen funcionando durante todo el proceso.

1. **Genera una llave nueva** (en tu equipo o en la consola de Render):

   ```
   python manage.py generate_encryption_key
   ```

2. **Ponla primero** en `ENCRYPTION_KEYS`, seguida de la actual: `nueva,anterior`. En Render: *Environment* → editar → guardar, lo que vuelve a desplegar el servicio. Desde ese momento todo lo nuevo se cifra con la nueva y lo anterior se sigue leyendo.

3. **Recifra todo** (credenciales, secretos TOTP y secretos de webhook) con la llave nueva:

   ```
   python manage.py rotate_encryption_keys
   ```

   Se puede repetir sin riesgo. Si alguna credencial no abre con ninguna llave, el comando la deja intacta, dice cuál es y termina con error: **no sigas al paso 4** hasta resolverlo (reemplazar su valor o recuperar la llave que falta).

4. **Comprueba** que no queda nada con la llave anterior:

   ```
   python manage.py rotate_encryption_keys --check
   ```

5. **Quita la llave anterior** de `ENCRYPTION_KEYS` y guarda.

Cada propietario también puede recifrar su espacio desde *Cuentas conectadas → Llave de cifrado*, útil si el paso 3 se interrumpió.

> Si se pierden **todas** las llaves, las credenciales no se pueden recuperar: hay que reemplazar su valor. Los secretos TOTP tampoco: cada persona debe desactivar y volver a activar la verificación en dos pasos con un código de respaldo.
