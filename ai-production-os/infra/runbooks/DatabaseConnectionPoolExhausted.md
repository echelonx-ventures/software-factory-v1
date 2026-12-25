# Runbook: DatabaseConnectionPoolExhausted

**Alert:** `DatabaseConnectionPoolExhausted`
**Severity:** Critical
**Expression:** `pg_stat_activity_count / pg_settings_max_connections > 0.9` for 2 minutes

## Summary

PostgreSQL connection usage has exceeded 90% of the configured maximum connections. New connections may be refused, causing application errors.

## Immediate Actions

### 1. Check current connection count and max

```bash
# Query current vs max connections
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT count(*) as current_connections,
          (SELECT setting::int FROM pg_settings WHERE name = 'max_connections') as max_connections,
          round(count(*)::numeric / (SELECT setting::numeric FROM pg_settings WHERE name = 'max_connections') * 100, 1) as usage_pct
   FROM pg_stat_activity;"
```

### 2. Identify slow or long-running queries

```bash
# Find queries running longer than 30 seconds
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT pid, now() - pg_stat_activity.query_start AS duration,
          usename, application_name, state, query
   FROM pg_stat_activity
   WHERE (now() - pg_stat_activity.query_start) > interval '30 seconds'
   ORDER BY duration DESC
   LIMIT 20;"
```

### 3. Identify idle connections in transaction

```bash
# Find connections stuck in transaction state
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT pid, now() - xact_start AS xact_duration,
          usename, application_name, state, query
   FROM pg_stat_activity
   WHERE state != 'idle'
     AND xact_start IS NOT NULL
   ORDER BY xact_duration DESC
   LIMIT 20;"
```

### 4. Kill idle connections to free up pool

```bash
# Kill idle connections older than 5 minutes
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT pg_terminate_backend(pid)
   FROM pg_stat_activity
   WHERE state = 'idle'
     AND state_change < now() - interval '5 minutes'
     AND pid != pg_backend_pid();"

# Kill idle-in-transaction connections older than 2 minutes
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT pg_terminate_backend(pid)
   FROM pg_stat_activity
   WHERE state = 'idle in transaction'
     AND state_change < now() - interval '2 minutes'
     AND pid != pg_backend_pid();"
```

### 5. Check application connection pool configuration

```bash
# Check how many connections each app holds
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT application_name, count(*) as connections
   FROM pg_stat_activity
   GROUP BY application_name
   ORDER BY count(*) DESC;"

# Check worker connection settings
docker exec ai_os_api env | grep -i connection
docker exec ai_os_worker env | grep -i pool
```

### 6. Increase max connections (if needed)

```bash
# Temporarily increase max connections (requires restart)
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "ALTER SYSTEM SET max_connections = 200;"

# Restart PostgreSQL to apply
docker restart ai_os_pg

# Verify new setting
sleep 10 && docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SHOW max_connections;"
```

## Long-term Fixes

1. **Implement connection pooling with PgBouncer**
   ```yaml
   # Add to docker-compose.yml
   pgbouncer:
     image: edoburu/pgbouncer:latest
     environment:
       DATABASE_URL: postgresql://$POSTGRES_USER:$POSTGRES_PASSWORD@postgres:5432/$POSTGRES_DB
       POOL_MODE: transaction
       MAX_CLIENT_CONN: 500
       DEFAULT_POOL_SIZE: 25
   ```

2. **Review application pool sizes** - Each worker/API instance should use a small pool (5-10 connections max)

3. **Add query timeout** in application code to prevent runaway queries from holding connections

4. **Monitor connection leaks** - Check for connections not returned to pool

## Escalation

If connections cannot be freed and the database is unresponsive:
1. Restart the entire application stack (not just DB) to clear connection pools
2. Consider emergency read-only mode for non-critical API endpoints
3. Page the DBA / infrastructure team
