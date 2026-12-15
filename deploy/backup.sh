#!/bin/sh
# Nightly logical backups of the FinSight database (run by the "backup" service in
# deploy/docker-compose.prod.yml). Each dump is pg_dump's custom format, restorable with
# pg_restore (docs/DEPLOYMENT.md §7). Files older than BACKUP_KEEP_DAYS days are deleted.
set -eu
keep="${BACKUP_KEEP_DAYS:-14}"
interval="${BACKUP_INTERVAL_SECONDS:-86400}"
umask 077
while true; do
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  target="/backups/finsight-${stamp}.dump"
  if pg_dump --format=custom --no-owner --file="${target}.partial"; then
    mv "${target}.partial" "${target}"
    echo "backup written: $(basename "${target}") ($(wc -c < "${target}") bytes)"
  else
    rm -f "${target}.partial"
    echo "backup FAILED at ${stamp}" >&2
  fi
  find /backups -maxdepth 1 -name 'finsight-*.dump' -type f -mtime "+${keep}" -print -delete
  sleep "${interval}"
done
