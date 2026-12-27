#!/usr/bin/env bash
# Backs up, then updates this server to the latest version from GitHub.
set -euo pipefail
cd "$(dirname "$0")/.."

docker compose exec -T backup python3 /app/backup.py now
git pull --ff-only
docker compose up -d --build
docker image prune -f > /dev/null
echo "Updated to $(git rev-parse --short HEAD)."
