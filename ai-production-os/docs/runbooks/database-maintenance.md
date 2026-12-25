# Runbook: Database Maintenance

> **Purpose:** PostgreSQL vacuum, analyze, reindex, and backup procedures.
>
> **Last Updated:** 2026-04-28

---

## 1. Routine Maintenance Schedule

| Task | Frequency | Duration | Impact |
|------|-----------|----------|--------|
| VACUUM ANALYZE | Daily | 1-5 min | Low (non-blocking) |
| REINDEX | Weekly | 5-15 min | Medium (locks table briefly) |
| Full VACUUM | Monthly | 10-30 min | High (locks table) |
| Backup | Daily | Variable | Low (pg_dump is non-blocking) |
| Statistics update | After bulk operations | 1-2 min | Low |

---

## 2. VACUUM and ANALYZE

### 2.1 Why Vacuum?

PostgreSQL uses MVCC (Multi-Version Concurrency Control). UPDATEs and DELETEs create dead tuples that consume space. VACUUM reclaims this space and updates the visibility map.

ANALYZE updates table statistics used by the query planner. Stale statistics lead to poor query plans.

### 2.2 Run VACUUM ANALYZE

```bash
# Connect to the database
docker compose exec postgres psql -U postgres -d ai_os

# Run VACUUM ANALYZE on all tables
VACUUM ANALYZE;

# Run on specific tables (higher traffic tables first)
VACUUM ANALYZE projects;
VACUUM ANALYZE tasks;
VACUUM ANALYZE agent_runs;
VACUUM ANALYZE artifacts;
```

### 2.3 Automated Daily Vacuum (Cron)

```bash
# Add to crontab (run daily at 3:00 AM)
0 3 * * * docker compose exec -T postgres psql -U postgres -d ai_os -c "VACUUM ANALYZE;" >> /var/log/pg-vacuum.log 2>&1
```

### 2.4 Check Dead Tuples

```sql
-- Check dead tuple count per table
SELECT
    schemaname,
    relname AS table_name,
    n_dead_tup,
    n_live_tup,
    last_vacuum,
    last_autovacuum,
    last_analyze
FROM pg_stat_user_tables
ORDER BY n_dead_tup DESC;
```

### 2.5 Autovacuum Configuration

PostgreSQL's autovacuum is enabled by default. Verify settings:

```sql
SELECT name, setting, unit FROM pg_settings
WHERE name LIKE '%autovacuum%'
ORDER BY name;
```

Key parameters to monitor:
- `autovacuum_max_workers` (default: 3)
- `autovacuum_naptime` (default: 1min)
- `autovacuum_vacuum_threshold` (default: 50)
- `autovacuum_vacuum_scale_factor` (default: 0.2)

---

## 3. REINDEX

### 3.1 When to Reindex

- After bulk data imports or deletions
- When index bloat exceeds 30%
- After upgrading PostgreSQL major version
- When queries use sequential scans unexpectedly

### 3.2 Check Index Bloat

```sql
-- Check index bloat estimation
SELECT
    schemaname,
    relname AS table_name,
    indexrelname AS index_name,
    pg_size_pretty(pg_relation_size(indexrelid)) AS index_size,
    idx_scan,
    idx_tup_read,
    idx_tup_fetch
FROM pg_stat_user_indexes
ORDER BY pg_relation_size(indexrelid) DESC;
```

### 3.3 Run REINDEX

```sql
-- Reindex a specific table
REINDEX TABLE projects;

-- Reindex a specific index
REINDEX INDEX idx_projects_status;

-- Reindex entire database (locks all tables)
REINDEX DATABASE ai_os;

-- Concurrent reindex (PostgreSQL 12+, does not block writes)
REINDEX INDEX CONCURRENTLY idx_projects_status;
```

### 3.4 Reindex via Docker

```bash
docker compose exec postgres psql -U postgres -d ai_os -c "REINDEX TABLE projects;"
docker compose exec postgres psql -U postgres -d ai_os -c "REINDEX TABLE tasks;"
```

---

## 4. Backup Procedures

### 4.1 Full Database Backup (pg_dump)

```bash
# Create backup
docker compose exec postgres pg_dump -U postgres ai_os > backup_$(date +%Y%m%d_%H%M%S).sql

# Compressed backup
docker compose exec postgres pg_dump -U postgres -Fc ai_os > backup_$(date +%Y%m%d_%H%M%S).dump

# Backup with custom host
docker compose exec postgres pg_dump -U postgres -h localhost -p 5432 ai_os > backup.sql
```

### 4.2 Schema-Only Backup

```bash
docker compose exec postgres pg_dump -U postgres --schema-only ai_os > schema_backup.sql
```

### 4.3 Automated Daily Backup (Cron)

```bash
# Add to crontab (daily at 2:00 AM, keep 30 days)
0 2 * * * docker compose exec -T postgres pg_dump -U postgres -Fc ai_os > /backups/backup_$(date +\%Y\%m\%d).dump && find /backups -name "backup_*.dump" -mtime +30 -delete
```

### 4.4 Restore from Backup

```bash
# Restore SQL dump
docker compose exec -T postgres psql -U postgres ai_os < backup.sql

# Restore custom format dump
docker compose exec postgres pg_restore -U postgres -d ai_os -c backup.dump

# Restore schema only
docker compose exec -T postgres psql -U postgres ai_os < schema_backup.sql
```

### 4.5 Backup Verification

```bash
# Verify backup file size (should be non-trivial)
ls -lh /backups/

# Test restore to a temporary database
docker compose exec postgres createdb -U postgres ai_os_test
docker compose exec -T postgres psql -U postgres ai_os_test < backup.sql
# Run basic queries to verify
docker compose exec postgres psql -U postgres ai_os_test -c "SELECT count(*) FROM projects;"
# Clean up
docker compose exec postgres dropdb -U postgres ai_os_test
```

---

## 5. Table and Index Maintenance

### 5.1 Check Table Sizes

```sql
SELECT
    schemaname,
    relname AS table_name,
    pg_size_pretty(pg_total_relation_size(relid)) AS total_size,
    pg_size_pretty(pg_relation_size(relid)) AS table_size,
    pg_size_pretty(pg_total_relation_size(relid) - pg_relation_size(relid)) AS index_size
FROM pg_catalog.pg_statio_user_tables
ORDER BY pg_total_relation_size(relid) DESC;
```

### 5.2 Check Unused Indexes

```sql
-- Find indexes with no scans
SELECT
    schemaname,
    relname AS table_name,
    indexrelname AS index_name,
    idx_scan,
    pg_size_pretty(pg_relation_size(indexrelid)) AS index_size
FROM pg_stat_user_indexes
WHERE idx_scan = 0
ORDER BY pg_relation_size(indexrelid) DESC;
```

### 5.3 Check Missing Indexes

```sql
-- Find tables with sequential scans but no index scans
SELECT
    relname AS table_name,
    seq_scan,
    seq_tup_read,
    idx_scan,
    idx_tup_fetch
FROM pg_stat_user_tables
WHERE seq_scan > 1000 AND idx_scan = 0
ORDER BY seq_tup_read DESC;
```

---

## 6. Connection Management

### 6.1 Check Active Connections

```sql
SELECT
    pid,
    usename,
    application_name,
    state,
    query_start,
    state_change,
    wait_event_type,
    wait_event,
    query
FROM pg_stat_activity
WHERE datname = 'ai_os'
ORDER BY query_start;
```

### 6.2 Terminate Idle Connections

```sql
-- Terminate connections idle for more than 30 minutes
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE datname = 'ai_os'
  AND state = 'idle'
  AND state_change < NOW() - INTERVAL '30 minutes';
```

### 6.3 Check Connection Pool Usage

The SQLAlchemy connection pool should be configured to match PostgreSQL's `max_connections`:

```sql
-- Check current vs max connections
SELECT count(*) AS current_connections,
       (SELECT setting::int FROM pg_settings WHERE name = 'max_connections') AS max_connections
FROM pg_stat_activity;
```

---

## 7. Performance Monitoring

### 7.1 Slow Query Log

Enable slow query logging:

```sql
-- Log queries taking longer than 1 second
ALTER SYSTEM SET log_min_duration_statement = 1000;
SELECT pg_reload_conf();
```

### 7.2 Query Plan Analysis

```sql
-- Analyze a query execution plan
EXPLAIN ANALYZE
SELECT * FROM projects WHERE status = 'active' ORDER BY created_at DESC LIMIT 10;

-- Include buffer usage
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM tasks WHERE project_id = 'some-uuid';
```

### 7.3 Replication Lag (if applicable)

```sql
-- Check replication status
SELECT
    client_addr,
    state,
    sent_lsn,
    write_lsn,
    flush_lsn,
    replay_lsn,
    write_lag,
    flush_lag,
    replay_lag
FROM pg_stat_replication;
```

---

## 8. Emergency Procedures

### 8.1 Database Won't Start

```bash
# Check logs
docker compose logs postgres

# Check disk space
docker compose exec postgres df -h

# Check for lock files
docker compose exec postgres ls -la /var/lib/postgresql/data/

# Reset (WARNING: destroys all data)
docker compose down -v
docker compose up -d postgres
```

### 8.2 Disk Space Critical

```bash
# Check space usage
docker compose exec postgres du -sh /var/lib/postgresql/data/*

# Force VACUUM FULL (requires extra disk space temporarily)
docker compose exec postgres psql -U postgres -d ai_os -c "VACUUM FULL;"

# Delete old data (customize as needed)
docker compose exec postgres psql -U postgres -d ai_os -c "DELETE FROM agent_runs WHERE created_at < NOW() - INTERVAL '90 days';"
```

### 8.3 Connection Limit Reached

```bash
# Terstrate all non-essential connections
docker compose exec postgres psql -U postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND datname = 'ai_os';"
```
