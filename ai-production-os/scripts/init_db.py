"""
init_db.py - Initialize the production database.

Runs all migrations in order, seeds demo data, and verifies all tables exist.

Usage:
    python scripts/init_db.py

Environment variables:
    DB_HOST     - PostgreSQL host (default: localhost)
    DB_PORT     - PostgreSQL port (default: 5432)
    DB_NAME     - Database name (default: ai_os)
    DB_USER     - Database user (default: postgres)
    DB_PASSWORD - Database password (default: postgres)
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import psycopg2
from psycopg2.extensions import IsolationLevel


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "ai_os")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

REQUIRED_TABLES = [
    "users",
    "organizations",
    "org_members",
    "projects",
    "project_modules",
    "tasks",
    "agent_runs",
    "artifacts",
    "qa_reports",
    "release_packages",
    "billing_events",
    "sessions",
    "leads",
    "deals",
    "audit_logs",
]


def get_connection():
    """Create a psycopg2 connection."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )


def run_migrations(conn):
    """Apply all SQL migration files in order."""
    print("[*] Applying migrations...")

    # Create migration tracking table
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                id SERIAL PRIMARY KEY,
                filename TEXT UNIQUE NOT NULL,
                applied_at TIMESTAMP NOT NULL DEFAULT NOW()
            );
        """)
    conn.commit()

    # Find and sort migration files
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))

    if not migration_files:
        print("[!] No migration files found in", MIGRATIONS_DIR)
        return

    with conn.cursor() as cur:
        for migration_path in migration_files:
            filename = migration_path.name

            # Check if already applied
            cur.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE filename = %s",
                (filename,),
            )
            if cur.fetchone()[0] > 0:
                print(f"  SKIP: {filename} (already applied)")
                continue

            print(f"  APPLY: {filename}")
            sql = migration_path.read_text()
            cur.execute(sql)
            cur.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s)",
                (filename,),
            )
            conn.commit()


def verify_tables(conn):
    """Verify that all required tables exist."""
    print("\n[*] Verifying tables...")
    with conn.cursor() as cur:
        cur.execute("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
            ORDER BY table_name;
        """)
        existing = {row[0] for row in cur.fetchall()}

    all_ok = True
    for table in REQUIRED_TABLES:
        if table in existing:
            print(f"  OK: {table}")
        else:
            print(f"  MISSING: {table}")
            all_ok = False

    return all_ok


def seed_demo_data(conn):
    """Seed the database with demo data for development/testing."""
    print("\n[*] Seeding demo data...")

    with conn.cursor() as cur:
        # Demo organization
        cur.execute("""
            SELECT id FROM organizations WHERE slug = 'demo-org' LIMIT 1;
        """)
        row = cur.fetchone()
        if row:
            org_id = row[0]
            print("  SKIP: Demo org already exists")
        else:
            org_id = str(uuid.uuid4())
            cur.execute("""
                INSERT INTO organizations (id, name, slug, plan, status)
                VALUES (%s, 'Demo Organization', 'demo-org', 'pro', 'active');
            """, (org_id,))
            print(f"  CREATED: organization {org_id}")

        # Demo user
        cur.execute("""
            SELECT id FROM users WHERE email = 'demo@example.com' LIMIT 1;
        """)
        row = cur.fetchone()
        if row:
            user_id = row[0]
            print("  SKIP: Demo user already exists")
        else:
            user_id = str(uuid.uuid4())
            cur.execute("""
                INSERT INTO users (id, email, password_hash, full_name, role, status)
                VALUES (%s, 'demo@example.com', '$2b$12$dummy_hash', 'Demo User', 'founder', 'active');
            """, (user_id,))
            print(f"  CREATED: user {user_id}")

        # Link user to org
        cur.execute("""
            SELECT id FROM org_members WHERE org_id = %s AND user_id = %s LIMIT 1;
        """, (org_id, user_id))
        if not cur.fetchone():
            cur.execute("""
                INSERT INTO org_members (org_id, user_id, role)
                VALUES (%s, %s, 'admin');
            """, (org_id, user_id))
            print(f"  CREATED: org member link")

        # Demo project
        cur.execute("""
            SELECT id FROM projects WHERE org_id = %s AND name = 'Demo Project' LIMIT 1;
        """, (org_id,))
        row = cur.fetchone()
        if row:
            project_id = row[0]
            print("  SKIP: Demo project already exists")
        else:
            project_id = str(uuid.uuid4())
            cur.execute("""
                INSERT INTO projects (id, org_id, user_id, name, prompt, status, priority)
                VALUES (%s, %s, %s, 'Demo Project', 'Build a task management app', 'draft', 50);
            """, (project_id, org_id, user_id))
            print(f"  CREATED: project {project_id}")

            # Demo modules
            modules = [
                (1, "planning", "phi4", []),
                (2, "database", "deepseek-coder:6.7b", ["planning"]),
                (3, "backend", "codestral", ["database"]),
                (4, "frontend", "qwen3-coder-next", ["backend"]),
                (5, "qa", "llama3:8b", ["frontend"]),
                (6, "review", "phi4", ["qa"]),
                (7, "release", "phi4", ["review"]),
            ]
            for seq, key, model, deps in modules:
                cur.execute("""
                    INSERT INTO project_modules (project_id, seq, module_key, model_name, depends_on, status)
                    VALUES (%s, %s, %s, %s, %s::jsonb, 'queued');
                """, (project_id, seq, key, model, str(deps).replace("'", '"')))
            print(f"  CREATED: 7 project modules")

        # Demo lead
        cur.execute("""
            SELECT id FROM leads WHERE email = 'prospect@acme.com' LIMIT 1;
        """)
        if not cur.fetchone():
            cur.execute("""
                INSERT INTO leads (name, email, company, source, status, budget)
                VALUES ('Acme Prospect', 'prospect@acme.com', 'Acme Inc', 'website', 'new', 5000);
            """)
            print("  CREATED: demo lead")

        # Demo billing event
        cur.execute("""
            INSERT INTO billing_events (org_id, event_type, amount, currency)
            VALUES (%s, 'project_create', 0.00, 'USD');
        """, (org_id,))
        print("  CREATED: demo billing event")

    conn.commit()


def main():
    """Main entry point."""
    print("=" * 50)
    print(" AI Production OS - Database Initialization")
    print("=" * 50)
    print(f"Host: {DB_HOST}:{DB_PORT}")
    print(f"Database: {DB_NAME}")
    print()

    # Connect
    try:
        conn = get_connection()
        conn.set_isolation_level(IsolationLevel.READ_COMMITTED)
    except Exception as e:
        print(f"[ERROR] Failed to connect to database: {e}")
        sys.exit(1)

    try:
        run_migrations(conn)
        tables_ok = verify_tables(conn)

        if tables_ok:
            seed_demo_data(conn)

            # Print summary
            print("\n[*] Table row counts:")
            with conn.cursor() as cur:
                for table in REQUIRED_TABLES:
                    cur.execute(f'SELECT COUNT(*) FROM "{table}"')
                    count = cur.fetchone()[0]
                    print(f"  {table:<25} {count}")

            print("\n[*] Database initialization complete.")
        else:
            print("\n[ERROR] Some tables are missing. Check migration output above.")
            sys.exit(1)

    finally:
        conn.close()


if __name__ == "__main__":
    main()
