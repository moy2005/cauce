# 0011. Política de acceso central y tokens limitados por el rol de quien los crea

**Estado:** aceptada · **Fecha:** 2026-12-21

## Contexto

Cada espacio de trabajo tiene cuatro roles (PLAN.md §2) y Cauce expone tanto pantallas como una API. Los dos riesgos principales son la escalada de rol y el IDOR entre espacios (PLAN.md §8). Si cada vista decide sus permisos por su cuenta, una vista nueva puede olvidar la comprobación.

## Decisión

- **Una sola política** en `workspaces/domain/policy.py`: una tabla rol → acciones y la función `can(rol, acción)`. Los roles son acumulativos (Lector ⊂ Operador ⊂ Editor ⊂ Propietario).
- **Cada vista de espacio** usa el decorador `workspace_view(acción)`. Resuelve el espacio de la URL y responde 404 a quien no es miembro, sin revelar que el espacio existe, o 403 a quien es miembro pero no tiene permiso. Los casos de uso vuelven a comprobar el permiso (defensa en profundidad).
- **Toda consulta con inquilino** pasa por `for_workspace()`; los ids de la URL siempre se buscan dentro del espacio actual.
- **Tokens de API por espacio.** Cada token tiene alcances explícitos (una fila por alcance, 1FN) y nunca puede más que el rol **actual** de quien lo creó: si a esa persona le bajan el rol, el token pierde esos permisos; si sale del espacio, deja de funcionar. Administrar el espacio (miembros, tokens, borrar) no se puede con token, solo con sesión. Del token solo se guarda su SHA-256 y se muestra completo una única vez.
- Los tokens viven en `workspaces`, no en `identity` como decía el borrador del plan: dependen del espacio y de la política, y `identity` está en una capa inferior.

## Alternativas

- **Permisos de Django (`auth.Permission`) o django-guardian:** pensados por modelo u objeto, no por espacio y rol; añaden tablas y consultas sin resolver el aislamiento entre espacios.
- **Tokens con alcances fijos al crearlos:** más simples, pero un token sobreviviría a que su creador perdiera el rol (escalada silenciosa).

## Consecuencias

- Las pruebas recorren solas las rutas de `urls.py`: una ruta nueva sin decorador hace fallar la suite. La matriz rol × acción se escribe a mano en la prueba, así que cambiar un permiso exige actualizarla.
- Autenticar un token cuesta dos consultas (token y rol actual). A esta escala es aceptable.
