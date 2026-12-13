#!/usr/bin/env bash
# Scheduled off-server backup for AIOS data (global_test.md #9).
#
# What it backs up:
#   - $VOICE_RECEPTIONIST_DATA (default data/voice-receptionist.json)
#   - data/*.json, data/*.db, data/*.sqlite3 at the top level of data/
#   - Postgres via pg_dump when DATABASE_URL is a postgres URL
# Bundled into one timestamped tar.gz in $BACKUP_DIR.
#
# Usage (Coolify scheduled command / cron, nightly):
#   bash scripts/backup-db.sh
# Env: BACKUP_DIR (default backups/), BACKUP_RCLONE_REMOTE (e.g.
#      r2:backups/aios — ships the archive off-server; REQUIRED for #9),
#      BACKUP_RETENTION_DAYS (default 14, local copies), DATA_DIR (default data)
#
# Restore drill:
#   tar -xzf "$BACKUP_DIR/latest.tar.gz" -C /tmp/aios-restore
#   cp /tmp/aios-restore/data/voice-receptionist.json data/voice-receptionist.json
set -euo pipefail
cd "$(dirname "$0")/.."

BACKUP_DIR="${BACKUP_DIR:-backups}"
DATA_DIR="${DATA_DIR:-data}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
mkdir -p "$BACKUP_DIR"

STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUP_DIR/backup-$STAMP.tar.gz"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Top-level data files only (subdirs hold drafts/caches we do not version here).
find "$DATA_DIR" -maxdepth 1 -type f \( -name '*.json' -o -name '*.db' -o -name '*.sqlite3' \) \
  -exec cp {} "$TMP/" \; 2>/dev/null || true

if [[ "${DATABASE_URL:-}" == postgres* ]]; then
  pg_dump --format=custom --no-owner --file="$TMP/postgres.dump"
fi

tar -czf "$OUT" -C "$TMP" .
ln -sf "$(basename "$OUT")" "$BACKUP_DIR/latest.tar.gz"
echo "backup written: $OUT ($(du -h "$OUT" | cut -f1))"

if [ -n "${BACKUP_RCLONE_REMOTE:-}" ]; then
  rclone copy "$OUT" "$BACKUP_RCLONE_REMOTE" --include "backup-*.tar.gz"
  echo "off-server copy: $BACKUP_RCLONE_REMOTE"
else
  echo "WARNING: BACKUP_RCLONE_REMOTE unset — backup is ON this server only." >&2
fi

find "$BACKUP_DIR" -name 'backup-*.tar.gz' -mtime +"$RETENTION_DAYS" -delete
