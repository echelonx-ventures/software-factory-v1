# Runbook: SlowResponse

**Alert:** `SlowResponse`
**Severity:** Warning
**Expression:** `histogram_quantile(0.95, rate(ai_os_http_request_duration_seconds_bucket[5m])) > 5` for 10 minutes

## Summary

The 95th percentile API response time has exceeded 5 seconds for over 10 minutes. Most users are experiencing slow response times, which may impact user experience and SLA compliance.

## Immediate Actions

### 1. Identify slow endpoints

```bash
# Query Prometheus for p95 response time by endpoint
curl -s 'http://localhost:9090/api/v1/query?query=histogram_quantile(0.95, rate(ai_os_http_request_duration_seconds_bucket[5m])) by (endpoint)' | python3 -m json.tool

# Sort to find the slowest
curl -s 'http://localhost:9090/api/v1/query?query=histogram_quantile(0.95, rate(ai_os_http_request_duration_seconds_bucket[5m])) by (endpoint)' \
  | python3 -c "import sys,json; data=json.load(sys.stdin); items=sorted(data['data']['result'], key=lambda x: float(x['value'][1]), reverse=True); [print(f'{r[\"metric\"][\"endpoint\"]}: {r[\"value\"][1]}s') for r in items]"
```

### 2. Check database queries

```bash
# Find slow queries currently running (longer than 5 seconds)
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT pid, now() - query_start AS duration,
          usename, state, left(query, 200) AS query_preview
   FROM pg_stat_activity
   WHERE state = 'active'
     AND (now() - query_start) > interval '5 seconds'
   ORDER BY duration DESC
   LIMIT 10;"

# Find most frequent slow queries in the last hour
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT calls, mean_exec_time, left(query, 100) AS query_preview
   FROM pg_stat_statements
   ORDER BY mean_exec_time DESC
   LIMIT 10;" 2>/dev/null || echo "pg_stat_statements not enabled"
```

### 3. Check cache performance

```bash
# Check Redis cache hit rate
curl -s 'http://localhost:9090/api/v1/query?query=rate(ai_os_cache_hits_total[5m]) / (rate(ai_os_cache_hits_total[5m]) + rate(ai_os_cache_misses_total[5m]))' | python3 -m json.tool

# Check Redis latency
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LATENCY LATEST

# Check Redis memory usage
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD INFO memory | grep -E "used_memory_human|maxmemory_human"

# Check Redis connected clients
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD INFO clients | grep connected_clients
```

### 4. Check CPU usage

```bash
# API container CPU usage
docker stats --no-stream ai_os_api

# Worker container CPU usage
docker stats --no-stream $(docker ps --filter "name=ai_os_worker" -q)

# Check if container is CPU-throttled
docker inspect ai_os_api --format='{{.HostConfig.CpuShares}}'
docker stats --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}" --no-stream $(docker ps --filter "name=ai_os" -q)

# Host-level CPU
top -l 1 | head -10 || sysctl -n machdep.cpu.brand_string
```

### 5. Check for database connection pool contention

```bash
# Current connection count
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT state, count(*) FROM pg_stat_activity GROUP BY state;"

# Connections waiting on lock
docker exec ai_os_pg psql -U $POSTGRES_USER -c \
  "SELECT count(*) FROM pg_locks WHERE NOT granted;"
```

### 6. Check application-level bottlenecks

```bash
# Check for slow model inference in API logs
docker logs --tail 200 ai_os_api 2>&1 | grep -i "slow\|timeout\|latency" | tail -20

# Check for external API call latency
docker logs --tail 500 ai_os_api 2>&1 | grep -i "external\|upstream\|timeout\|retry" | tail -20

# Check for Python-level blocking
docker exec ai_os_api python3 -c "import sys; print(sys.version)"
docker logs --tail 200 ai_os_worker 2>&1 | grep -i "deadlock\|blocking\|lock" | tail -20
```

## Common Causes

1. **N+1 database queries** - Code is executing too many sequential DB queries
   - Fix: Add database indexes, use JOINs, or implement query batching

2. **Missing cache** - Cache expired or cache hit rate dropped
   - Fix: Check cache TTLs, verify Redis is healthy, warm cache if needed

3. **Database slow queries** - Missing indexes, table bloat, or lock contention
   - Fix: Run ANALYZE, add indexes, or kill blocking queries

4. **CPU saturation** - Container at CPU limit or host overloaded
   - Fix: Increase CPU limits, optimize code, or scale horizontally

5. **External dependency slow** - Model inference, upstream API, or file I/O
   - Fix: Add timeout handling, circuit breakers, or async processing

6. **Large payloads** - API returning too much data or processing large requests
   - Fix: Add pagination, compress responses, or implement streaming

## Escalation

If response times cannot be improved within 15 minutes:
1. Consider enabling degraded mode (reduce features that cause slow responses)
2. Scale API horizontally if possible
3. Page the on-call engineer for application-level investigation
4. Document in incident log and create post-mortem task
