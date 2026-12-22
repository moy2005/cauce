# Respaldo y restauración

La base guarda todo: cuentas, flujos, ejecuciones y credenciales cifradas. Una copia sirve solo si se tienen también las **llaves** (`ENCRYPTION_KEYS`) que había al hacerla.

> Guarda las llaves en un gestor de contraseñas, nunca junto a las copias. Con las dos cosas en el mismo lugar, el cifrado no protege nada.

## Copiar

En local, con Docker:

```
docker compose run --rm respaldar
```

La copia queda en `respaldos/`, que no se sube a GitHub, con su huella SHA-256. Se conservan las 14 más recientes (`BACKUP_KEEP`). No incluye las sesiones abiertas: tras restaurar, cada persona vuelve a entrar.

Para la base de Neon, usa su dirección **directa** (sin `-pooler`) y tu propia terminal, para que la contraseña no quede en un archivo:

```
docker compose run --rm -e DATABASE_URL="<dirección directa de Neon>" respaldar
```

La versión de `postgres` en `compose.yaml` debe ser igual o mayor que la del servidor.

**Cada cuánto:** una vez por semana y siempre antes de una migración o de rotar llaves. Neon gratuito permite además volver a cualquier momento de las últimas 6 horas desde su panel, útil para un error recién cometido.

## Restaurar

1. **Detén Cauce** para que nadie escriba: `docker compose stop web worker beat`. En Render, *Suspend*.

2. **Crea una base vacía.** Nunca se restaura encima de la dañada: puede hacer falta para comparar.

   ```
   docker compose exec db psql -U postgres -c "CREATE DATABASE cauce_nueva OWNER cauce_migrator"
   ```

   En Neon: *Databases → New database*.

3. **Restaura** en la nueva. Es todo o nada, y se niega si la base ya tiene tablas:

   ```
   docker compose run --rm -e DATABASE_URL="postgres://cauce_migrator:cauce_migrator_local@db:5432/cauce_nueva" restaurar cauce-AAAAMMDD-HHMMSS.dump
   ```

4. **Da permisos** al usuario de la aplicación (en Neon, con el usuario dueño y sin `docker compose exec db`):

   ```
   docker compose exec db psql -U postgres -d cauce_nueva -c "GRANT USAGE ON SCHEMA public TO cauce_app; GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO cauce_app; GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO cauce_app; ALTER DEFAULT PRIVILEGES FOR ROLE cauce_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO cauce_app; ALTER DEFAULT PRIVILEGES FOR ROLE cauce_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO cauce_app"
   ```

5. **Comprueba** antes de abrir. Revisa que no falten migraciones, que la bitácora siga protegida y que cada secreto abra con las llaves actuales; muestra cuántas filas hay por tabla:

   ```
   docker compose run --rm -e DATABASE_URL="postgres://cauce_migrator:cauce_migrator_local@db:5432/cauce_nueva" web python manage.py check_restore
   ```

   Si dice que hay secretos que no abren, faltan las llaves de cuando se hizo la copia: agrégalas al final de `ENCRYPTION_KEYS`.

6. **Apunta Cauce a la base nueva** (`DATABASE_URL`) y arráncalo.

Qué pasa con lo que estaba corriendo al hacer la copia: las ejecuciones de más de una hora se marcan como vencidas sin volver a llamar a nadie; las más recientes se retoman. Los horarios recuperan solo su último turno.

## Prueba

```
uv run python infra/pruebas/correr.py subir
uv run python infra/pruebas/correr.py respaldo
```

Copia una base con datos, la restaura en otra, compara las filas de cada tabla, abre todos los secretos, y confirma que con otras llaves avisa y que no escribe sobre una base ocupada. Corre cada noche en GitHub Actions. El 22/12/2026, copiar y restaurar tomó 8.6 segundos con unas 700 ejecuciones.
