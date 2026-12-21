# 0005. Credenciales cifradas con MultiFernet, contexto por registro y rotación sin pérdida

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

Cauce guarda tokens y contraseñas de servicios externos (Slack, GitHub, correo…) para usarlos en los flujos. Si alguien obtiene una copia de la base de datos, no debe poder leerlos. La propuesta original usaba Fernet con una sola llave: cambiarla obligaba a recifrar a mano, y nada impedía copiar el cifrado de una fila a otra.

## Decisión

- **Fernet** (AES-128-CBC + HMAC-SHA256, de `cryptography`) con **MultiFernet**. `ENCRYPTION_KEYS` lista llaves separadas por comas: la primera cifra y todas descifran.
- Cada fila guarda `key_id`, la huella (8 hex del SHA-256) de la llave que la cifró. Así se sabe qué falta rotar sin descifrar nada.
- **Contexto dentro del cifrado:** se cifra `cauce1␀<contexto>␀<valor>`, con contexto `credential:<id>` o `totp:<user_id>`. Al descifrar se compara: el cifrado de una fila no abre en otra. Fernet no tiene datos asociados (AAD); esto los sustituye.
- **Solo escritura:** ninguna pantalla ni respuesta de API devuelve el valor. Solo el motor lo descifra (`reveal`), siempre dentro del espacio de la credencial y dentro de `secret_scope()`, que anota los valores para que la redacción los reemplace por «•••» en logs y salidas.
- **Rotación:** `rotate_encryption_keys` recifra por lotes lo que no usa la llave principal. Cambia una fila solo si conserva su `key_id` anterior, así no pisa un reemplazo hecho al mismo tiempo. Una fila que no abre con ninguna llave se deja intacta y se informa. El secreto TOTP de la fase 3 usa el mismo mecanismo.
- Las llaves de desarrollo y pruebas están en el repositorio a propósito; decodificadas empiezan con `cauce-`, y producción se niega a arrancar con ellas.

## Alternativas

- **AES-GCM directo (AEAD):** tiene datos asociados nativos, pero hay que manejar nonces y formato a mano. Fernet es un formato cerrado y difícil de usar mal.
- **Un servicio de llaves (KMS, Vault de HashiCorp):** mejor separación, pero de pago o con servidor propio; fuera de la restricción de planes gratuitos.
- **pgcrypto en PostgreSQL:** la llave tendría que viajar en cada consulta y podría quedar en los logs de la base.

## Consecuencias

- Perder todas las llaves equivale a perder las credenciales: hay que reemplazarlas una por una. La guía de rotación lo advierte.
- La llave vive en una variable de entorno del servicio (Render): quien tenga acceso al panel del servicio puede leerla.
- `hint` guarda en claro los últimos 4 caracteres de un secreto de 16 o más; con menos, no guarda nada.
