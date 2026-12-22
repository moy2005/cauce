#!/bin/sh
# Copia completa de la base en /respaldos. Uso: docs/operacion/respaldo-y-restauracion.md
# La copia lleva correos y contenido de las personas; las credenciales van cifradas.
set -eu
: "${DATABASE_URL:?Falta DATABASE_URL}"
KEEP="${KEEP:-14}"
umask 077
file="/respaldos/cauce-$(date -u +%Y%m%d-%H%M%S).dump"

# Sin dueños ni permisos: se restaura con otro usuario. Sin sesiones abiertas: no hacen falta.
pg_dump --format=custom --no-owner --no-privileges --exclude-table-data=django_session \
  --file "$file.parcial" "$DATABASE_URL"
pg_restore --list "$file.parcial" > /dev/null  # el archivo se puede leer
mv "$file.parcial" "$file"
(cd /respaldos && sha256sum "$(basename "$file")" > "$(basename "$file").sha256")

# Solo se borran copias de este programa, las más viejas, después de guardar la nueva.
ls -1 /respaldos/cauce-*.dump | sort -r | tail -n "+$((KEEP + 1))" | while read -r old; do
  rm -f "$old" "$old.sha256"
done
echo "Copia lista: respaldos/$(basename "$file") ($(du -h "$file" | cut -f1))"
