#!/bin/sh
# Roles separados (mínimo privilegio):
# - cauce_migrator: dueño de las tablas; ejecuta migraciones y pruebas.
# - cauce_app: lo usan la web y los workers; solo lee y escribe filas, no cambia tablas.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v migrator_pw="$CAUCE_MIGRATOR_PASSWORD" -v app_pw="$CAUCE_APP_PASSWORD" <<'SQL'
CREATE ROLE cauce_migrator LOGIN CREATEDB PASSWORD :'migrator_pw';
CREATE ROLE cauce_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
CREATE DATABASE cauce OWNER cauce_migrator;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname cauce <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO cauce_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cauce_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO cauce_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cauce_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO cauce_app;
SQL
