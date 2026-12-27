#!/usr/bin/env bash
# Replaces the website's data with a backup from the backups folder.
#
#   ./scripts/restore.sh backup-20270101T020000Z.sfb
#
# On a new server, first put the old server's .env here: its PII_ENCRYPTION_KEY
# opens the backup.
set -euo pipefail
cd "$(dirname "$0")/.."

file="${1:-}"
if [ -z "$file" ] || [ ! -f "backups/$(basename "$file")" ]; then
    echo "Usage: ./scripts/restore.sh FILE"
    echo "Backups in the backups folder:"
    ls -1 backups 2>/dev/null | grep '\.sfb$' || echo "  none"
    exit 1
fi
file=$(basename "$file")

if [ "${2:-}" != "--yes" ]; then
    echo "This replaces all accounts, projects and settings with those in $file."
    read -r -p "Type RESTORE to continue: " answer
    [ "$answer" = "RESTORE" ] || { echo "Nothing was changed."; exit 1; }
fi

docker compose stop frontend api worker backup
docker compose up -d --wait postgres
# Creates the shared data folder with the right owner when this is a new server
docker compose run --rm --no-deps --entrypoint true api
restored=0
docker compose run --rm --no-deps backup restore "$file" || restored=$?
docker compose up -d
exit $restored
