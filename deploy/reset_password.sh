#!/usr/bin/env bash
# Set a new password for any TryOn account on the server.
#   bash deploy/reset_password.sh                 lists the accounts
#   bash deploy/reset_password.sh EMAIL           makes a strong random password and prints it
#   bash deploy/reset_password.sh EMAIL PASSWORD  sets that password (at least 10 characters)
set -euo pipefail
cd "$(dirname "$0")/.."
RUN_AS=${TRYON_RUN_AS:-tryon}
run() { if id "$RUN_AS" >/dev/null 2>&1 && [ "$(id -un)" != "$RUN_AS" ]; then sudo -u "$RUN_AS" "$@"; else "$@"; fi; }
if [ $# -eq 0 ]; then run .venv/bin/python scripts/reset_password.py --list
elif [ $# -eq 1 ]; then run .venv/bin/python scripts/reset_password.py "$1"
else run .venv/bin/python scripts/reset_password.py "$1" --password "$2"; fi
