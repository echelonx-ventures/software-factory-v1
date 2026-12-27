#!/usr/bin/env bash
# ============================================================================
# run_migrations.sh - Apply all SQL migrations in order
#
# Usage:
#   ./scripts/run_migrations.sh
#
# Environment variables:
#   DB_HOST     - PostgreSQL host (default: localhost)
#   DB_PORT     - PostgreSQL port (default: 5432)
#   DB_NAME     - Database name (default: ai_os)
#   DB_USER     - Database user (default: postgres)
#   DB_PASSWORD - Database password (default: postgres)
# ============================================================================

set -euo pipefail

# Configuration from env
DB_HOST="${DB_HOST:-localhost}"
DB_PORT="${DB_PORT:-5432}"
DB_NAME="${DB_NAME:-ai_os}"
DB_USER="${DB_USER:-postgres}"
DB_PASSWORD="${DB_PASSWORD:-postgres}"

MIGRATIONS_DIR="$(cd "$(dirname "$0")/../migrations" && pwd)"

export PGPASSWORD="$DB_PASSWORD"

psql_cmd="psql -v ON_ERROR_STOP=1 -h $DB_HOST -p $DB_PORT -U $DB_USER -d $DB_NAME"

echo "============================================"
echo " AI Production OS - Database Migration Runner"
echo "============================================"
echo ""
echo "Host:     $DB_HOST:$DB_PORT"
echo "Database: $DB_NAME"
echo "User:     $DB_USER"
echo "Migrations: $MIGRATIONS_DIR"
echo ""

# Create migration tracking table
echo "[1/5] Creating migration tracking table..."
$psql_cmd -c "
CREATE TABLE IF NOT EXISTS schema_migrations (
    id SERIAL PRIMARY KEY,
    filename TEXT UNIQUE NOT NULL,
    applied_at TIMESTAMP NOT NULL DEFAULT NOW()
);
"

# Apply migrations in order
echo "[2/5] Applying migrations..."
MIGRATION_FILES=$(find "$MIGRATIONS_DIR" -name '*.sql' -type f | sort)

for migration in $MIGRATION_FILES; do
    filename=$(basename "$migration")

    # Check if already applied
    already_applied=$($psql_cmd -t -A -c "
        SELECT COUNT(*) FROM schema_migrations WHERE filename = '$filename';
    ")

    if [ "$already_applied" -gt 0 ]; then
        echo "  SKIP: $filename (already applied)"
        continue
    fi

    echo "  APPLY: $filename"
    # One transaction: a migration is recorded only if all of it applied
    $psql_cmd --single-transaction -f "$migration" \
        -c "INSERT INTO schema_migrations (filename) VALUES ('$filename');"
done

# Verify tables exist
echo ""
echo "[3/5] Verifying tables..."
REQUIRED_TABLES=(
    users
    organizations
    org_members
    projects
    project_modules
    tasks
    agent_runs
    artifacts
    qa_reports
    release_packages
    billing_events
    sessions
    leads
    deals
    audit_logs
)

for table in "${REQUIRED_TABLES[@]}"; do
    exists=$($psql_cmd -t -A -c "
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = '$table';
    ")
    if [ "$exists" -eq 1 ]; then
        echo "  OK: $table"
    else
        echo "  MISSING: $table"
        exit 1
    fi
done

# Show applied migrations
echo ""
echo "[4/5] Applied migrations:"
$psql_cmd -c "SELECT filename, applied_at FROM schema_migrations ORDER BY applied_at;"

# Show table counts
echo ""
echo "[5/5] Table row counts:"
for table in "${REQUIRED_TABLES[@]}"; do
    count=$($psql_cmd -t -A -c "SELECT COUNT(*) FROM $table;")
    printf "  %-25s %s\n" "$table" "$count"
done

echo ""
echo "Migration complete."
