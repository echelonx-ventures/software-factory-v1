#!/usr/bin/env bash
# Creates .env with random passwords and keys. Never overwrites an existing one.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -e .env ]; then
    echo ".env already exists, so nothing was changed."
    exit 0
fi

setup_code=$(openssl rand -hex 8)
umask 077
while IFS= read -r line; do
    case "$line" in
        JWT_SECRET_KEY=) line="$line$(openssl rand -hex 32)" ;;
        PII_ENCRYPTION_KEY=) line="$line$(openssl rand -base64 32)" ;;
        SETUP_CODE=) line="$line$setup_code" ;;
        *=changeme) line="${line%changeme}$(openssl rand -hex 16)" ;;
    esac
    printf '%s\n' "$line"
done < .env.example > .env.new
mv .env.new .env

echo "Created .env. Your setup code is: $setup_code"
echo "Next: run 'docker compose up -d --build', open the website, sign up, and enter the code."
