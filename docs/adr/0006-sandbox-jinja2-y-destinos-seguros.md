# 0006. Plantillas en sandbox de Jinja2 y salidas a la red solo hacia internet

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

Quien edita un flujo escribe plantillas (`{{ trigger.body.email }}`) y elige a qué URL llama un paso. Las dos cosas corren en nuestros servidores con los datos y credenciales del espacio. Una plantilla podría intentar llegar a Python (SSTI) o colgar el worker; una URL podría apuntar a la red interna, a `localhost` o al servicio de metadatos de la nube (SSRF). Ninguna de las dos protecciones puede depender de que la persona sea de confianza: basta con un rol de edición.

## Decisión

**Plantillas.**

- `ImmutableSandboxedEnvironment` con `StrictUndefined`. Un dato inexistente es un error, no un texto vacío. No se pueden modificar listas ni diccionarios.
- Sin variables globales (ni `range`, `cycler`, `lipsum` ni `namespace`) y solo una lista blanca de filtros.
- `**` y `*` interceptados. La potencia tiene un máximo de 1000. Repetir texto o listas no puede pasar del tamaño máximo del resultado.
- Límites:
  - plantilla ≤ 8 KB;
  - resultado ≤ 256 KB, contado mientras se genera;
  - 100 ms por campo, con un rastreador (`sys.settrace`) activo solo en el código compilado de la plantilla.
- Un texto que es solo `{{ expr }}` devuelve el valor con su tipo (número, lista, booleano). Así funcionan las condiciones y los filtros.
- Los campos numéricos, booleanos y de opciones de un plugin son literales. Solo los textos y el JSON libre aceptan plantillas. La configuración se valida con Pydantic **después** de evaluarla.

**Red.**

- Solo `http` y `https`, sin usuario ni contraseña en la URL.
- El nombre se resuelve y se rechaza si **alguna** dirección no es pública. Cuentan como no públicas:
  - privadas, loopback, link-local, CGNAT, multicast y reservadas;
  - las IPv4 incrustadas en IPv6: mapeadas, NAT64, 6to4 y Teredo.

  Las IP literales y las formas numéricas raras (`127.1`, `0x7f000001`, `2130706433`) se normalizan sin pasar por DNS.
- La conexión va a la **IP ya validada**, con `Host` y SNI del nombre original. Así un DNS que cambia entre la validación y la conexión no sirve de nada.
- Las redirecciones se siguen a mano, hasta 3, y cada una se valida de nuevo. Al cambiar de servidor se quitan `Authorization`, `Cookie` y la autenticación básica.
- Respuesta ≤ 5 MB, leída en partes, y 30 s en total. Se ignoran los proxies del entorno.
- SMTP usa el mismo filtro: se conecta a la IP validada y verifica el certificado con el nombre del servidor.
- Los plugins no tocan la red ni la base directamente. Solo usan los puertos de `StepContext`: HTTP seguro, tablas del espacio, SMTP, reloj y log.

## Alternativas

- **Plantillas propias (solo `{{ ruta.a.dato }}`):** más seguras, pero sin filtros, condiciones ni bucles; habría que inventar un lenguaje.
- **Evaluar plantillas en un proceso aparte con límite de CPU:** aísla mejor, pero cuesta un proceso por campo y no cabe en el plan gratuito.
- **Lista negra de nombres (`localhost`, `metadata`):** se esquiva con DNS propio, formas numéricas o redirecciones.
- **Proxy de salida (smokescreen):** buena opción con servidores propios; en Render gratis no hay dónde correrlo.

## Consecuencias

- Las suites `tests/unit/templating/test_sandbox.py` y `tests/unit/plugins/test_ssrf.py` son criterio de cierre: una regresión rompe el CI.
- No se puede llamar a servicios de la red privada ni a `localhost`, tampoco en desarrollo. Para pruebas locales se usan dobles del transporte.
- Mientras se evalúa una plantilla, el rastreador del límite de tiempo pausa la cobertura y el depurador. Por eso algunas líneas del sandbox salen sin cubrir aunque las pruebas pasen por ellas.
- Un plugin nuevo solo necesita su modelo Pydantic: el formulario, la validación al publicar y la prueba de contrato salen de ahí.
