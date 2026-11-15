#!/usr/bin/env bash
# Nightly PostgreSQL backup with retention. Example cron (02:30):
#   30 2 * * * /srv/neurofocus-backend/scripts/backup.sh >> /var/log/neurofocus-backup.log 2>&1
# Restore into an EMPTY database:
#   pg_restore --clean --if-exists --no-owner -d "$POSTGRES_DB" /var/backups/neurofocus/neurofocus-YYYYmmdd-HHMMSS.dump
set -euo pipefail

DIR="${BACKUP_DIR:-/var/backups/neurofocus}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
DB="${POSTGRES_DB:-neurofocus}"

umask 077                                   # backups contain personal data: owner-only
mkdir -p "$DIR"
file="$DIR/neurofocus-$(date +%Y%m%d-%H%M%S).dump"
pg_dump --format=custom --no-owner --file="$file.partial" "$DB"
mv "$file.partial" "$file"
pg_restore --list "$file" > /dev/null      # the archive is readable
find "$DIR" -name 'neurofocus-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "$(date +%Y-%m-%dT%H:%M:%S%z) backup ok: $file ($(du -h "$file" | cut -f1))"
