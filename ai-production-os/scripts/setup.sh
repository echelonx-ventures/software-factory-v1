#!/usr/bin/env bash
# Creates .env with random passwords and keys. Never overwrites an existing one.
#
#   ./scripts/setup.sh                for this computer
#   ./scripts/setup.sh example.com    for a server: HTTPS for that domain, hardened settings
set -euo pipefail
cd "$(dirname "$0")/.."

domain="${1:-}"
if [ -n "$domain" ] && ! [[ "$domain" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
    echo "Give only the domain, for example: ./scripts/setup.sh example.com"
    exit 1
fi

use_domain() {
    [ -n "$domain" ] || return 0
    printf '\n# Serve %s over HTTPS\nDOMAIN=%s\nCOMPOSE_FILE=%s\n' "$domain" "$domain" \
        "docker-compose.yml:docker-compose.prod.yml:docker-compose.https.yml" >> .env
}

if [ -e .env ]; then
    if [ -n "$domain" ] && ! grep -q '^DOMAIN=' .env; then
        use_domain
        echo "Added $domain to .env. Run 'docker compose up -d --build' to apply it."
    else
        echo ".env already exists, so nothing was changed."
    fi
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
use_domain

echo "Created .env. Your setup code is: $setup_code"
echo "Next: run 'docker compose up -d --build', open ${domain:+https://}${domain:-the website}, sign up, and enter the code."
