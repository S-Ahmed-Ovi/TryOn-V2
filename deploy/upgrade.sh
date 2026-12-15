#!/usr/bin/env bash
# Upgrade TryOn on the server: backup -> git pull -> install -> migrate -> restart -> health check.
# Run from the TryOn folder as a user that may use sudo:   bash deploy/upgrade.sh
# Settings (environment variables, all optional):
#   TRYON_SERVICE=tryon-api   TRYON_TRACKING_SERVICE=tryon-tracking   TRYON_RUN_AS=tryon   TRYON_BACKUP_DIR=~/tryon-backups
set -euo pipefail
cd "$(dirname "$0")/.."
API=${TRYON_SERVICE:-tryon-api}
TRACK=${TRYON_TRACKING_SERVICE:-tryon-tracking}
RUN_AS=${TRYON_RUN_AS:-tryon}
BACKUPS=${TRYON_BACKUP_DIR:-$HOME/tryon-backups}
STAMP=$(date +%Y%m%d-%H%M%S)
PY=.venv/bin/python
say() { printf '\n== %s\n' "$*"; }

[ -x "$PY" ] || { echo "No .venv here. Run this from the TryOn folder (e.g. /srv/tryon)."; exit 1; }
DB_URL=$(grep -E '^TRYON_DATABASE_URL=' .env | tail -1 | cut -d= -f2-)
[ -n "$DB_URL" ] || { echo "TRYON_DATABASE_URL is not set in .env"; exit 1; }
PG_URL=${DB_URL/postgresql+psycopg:/postgresql:}

say "Backup to $BACKUPS/$STAMP"
mkdir -p "$BACKUPS/$STAMP"
git rev-parse HEAD > "$BACKUPS/$STAMP/commit.txt"
pg_dump -Fc "$PG_URL" > "$BACKUPS/$STAMP/database.dump"
STORAGE=$(grep -E '^TRYON_STORAGE_DIR=' .env | tail -1 | cut -d= -f2-); STORAGE=${STORAGE:-storage}
[ -d "$STORAGE" ] && tar czf "$BACKUPS/$STAMP/storage.tgz" "$STORAGE"
cp .env "$BACKUPS/$STAMP/env.backup"
echo "$BACKUPS/$STAMP" > "$BACKUPS/latest"
echo "Saved: commit, database, storage, .env"

say "Update the code"
git pull --ff-only

say "Install"
$PY -m pip install -e . --quiet

say "Migrate the database"
$PY -m alembic upgrade head

say "Analytics rollups"
sudo -u "$RUN_AS" $PY -m tryon rollups || $PY -m tryon rollups || echo "(rollups will be built by the daily maintenance)"

say "Restart"
sudo systemctl restart "$API"
systemctl list-unit-files "$TRACK.service" >/dev/null 2>&1 && sudo systemctl restart "$TRACK" || echo "($TRACK not installed - live camera tracking runs in $API)"
sleep 3

say "Health check"
PORT=$(grep -E '^TRYON_PORT=' .env | tail -1 | cut -d= -f2-); PORT=${PORT:-8000}
if curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null; then echo "TryOn answers on port $PORT."; else
  echo "TryOn does not answer. Logs: journalctl -u $API -n 80"; echo "Roll back with: bash deploy/rollback.sh"; exit 1; fi
$PY -m tryon doctor || true
printf '\nUpgrade finished. Backup: %s\n' "$BACKUPS/$STAMP"
