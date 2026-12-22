#!/bin/sh
# Restaura una copia en una base VACÍA. Nunca escribe sobre una que ya tenga tablas.
set -eu
: "${DATABASE_URL:?Falta DATABASE_URL}"
name="${1:?Falta el nombre del archivo, por ejemplo cauce-20261222-030000.dump}"
cd /respaldos
file="$(basename "$name")"
[ -f "$file" ] || { echo "No existe respaldos/$file"; exit 1; }
[ ! -f "$file.sha256" ] || sha256sum -c "$file.sha256"

tables="$(psql -XAt "$DATABASE_URL" -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")"
if [ "$tables" != "0" ]; then
  echo "La base de destino ya tiene $tables tablas. Crea una vacía y vuelve a intentarlo."
  exit 1
fi
# Todo o nada: si algo falla, la base queda vacía otra vez.
pg_restore --exit-on-error --single-transaction --no-owner --no-privileges \
  --dbname "$DATABASE_URL" "$file"
echo "Restaurada. Ahora comprueba: python manage.py check_restore"
