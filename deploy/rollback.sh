#!/usr/bin/env bash
# Go back to the code from before the last deploy/upgrade.sh (the database stays: every migration is additive, so the
# previous version runs on it). Add --restore-database to also restore the database dump made by that upgrade.
#   bash deploy/rollback.sh                    bash deploy/rollback.sh --restore-database
set -euo pipefail
cd "$(dirname "$0")/.."
API=${TRYON_SERVICE:-tryon-api}
TRACK=${TRYON_TRACKING_SERVICE:-tryon-tracking}
BACKUPS=${TRYON_BACKUP_DIR:-$HOME/tryon-backups}
LAST=$(cat "$BACKUPS/latest" 2>/dev/null || true)
[ -n "$LAST" ] && [ -f "$LAST/commit.txt" ] || { echo "No backup found in $BACKUPS (deploy/upgrade.sh makes one)."; exit 1; }
COMMIT=$(cat "$LAST/commit.txt")
echo "Going back to commit $COMMIT (backup $LAST)"
git checkout "$COMMIT" -- .
.venv/bin/python -m pip install -e . --quiet
if [ "${1:-}" = "--restore-database" ]; then
  DB_URL=$(grep -E '^TRYON_DATABASE_URL=' .env | tail -1 | cut -d= -f2-); PG_URL=${DB_URL/postgresql+psycopg:/postgresql:}
  echo "Restoring the database from $LAST/database.dump (this replaces today's data)"
  pg_restore --clean --if-exists --no-owner -d "$PG_URL" "$LAST/database.dump"
fi
sudo systemctl restart "$API"
systemctl list-unit-files "$TRACK.service" >/dev/null 2>&1 && sudo systemctl restart "$TRACK" || true
echo "Rolled back. To return to the newest code later: git checkout main -- . && bash deploy/upgrade.sh"
