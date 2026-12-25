# Runbook: HighErrorRate

**Alert:** `HighErrorRate`
**Severity:** Warning
**Expression:** `rate(ai_os_http_requests_total{status_code=~"5.."}[5m]) / rate(ai_os_http_requests_total[5m]) > 0.05` for 5 minutes

## Summary

More than 5% of HTTP requests are returning 5xx error responses over the last 5 minutes. This indicates a reliability issue with the API.

## Immediate Actions

### 1. Check recent deployments

```bash
# Check git log for recent changes
cd /Users/bipin/projects/software-factory-v1/ai-production-os
git log --oneline -10 --since="24 hours ago"

# Check which containers were recently restarted
docker ps --filter "name=ai_os" --format "table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}"

# If a recent deployment caused the issue, consider rollback
git log --oneline -1  # most recent commit
# To rollback: git revert <commit> && docker-compose down && docker-compose up -d --build
```

### 2. Identify error patterns from API logs

```bash
# Check API container logs for recent errors
docker logs --tail 200 ai_os_api 2>&1 | grep -i "error\|exception\|traceback" | tail -30

# Check for specific error types
docker logs --tail 500 ai_os_api 2>&1 | grep -o '"error_type":"[^"]*"' | sort | uniq -c | sort -rn

# Check for database connection errors
docker logs --tail 500 ai_os_api 2>&1 | grep -i "connection\|timeout\|db\|postgres" | tail -20
```

### 3. Check error rate by endpoint

```bash
# Query Prometheus for error rate per endpoint
curl -s 'http://localhost:9090/api/v1/query?query=sum(rate(ai_os_http_requests_total{status_code=~"5.."}[5m])) by (endpoint)' | python3 -m json.tool

# Query for total request rate per endpoint
curl -s 'http://localhost:9090/api/v1/query?query=sum(rate(ai_os_http_requests_total[5m])) by (endpoint)' | python3 -m json.tool
```

### 4. Check dependency health

```bash
# Check database health
docker exec ai_os_pg pg_isready -U $POSTGRES_USER
docker exec ai_os_pg psql -U $POSTGRES_USER -c "SELECT 1"

# Check Redis health
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD ping

# Check  health (if build API depends on it)
curl -s http://localhost:11434/api/tags | python3 -m json.tool

# Check worker health
curl -s http://localhost:9001/health | python3 -m json.tool
```

### 5. Check for resource pressure on API

```bash
# API container resource usage
docker stats --no-stream ai_os_api

# API container restart count
docker inspect ai_os_api --format='{{.RestartCount}}'

# Check for OOM kills
docker inspect ai_os_api --format='{{.State.OOMKilled}}'
```

### 6. Check for external dependency failures

```bash
# Check for timeout or connection refused errors in API logs
docker logs --tail 500 ai_os_api 2>&1 | grep -i "timeout\|connection refused\|ECONNREFUSED\|ECONNRESET" | tail -20

# Check DNS resolution
docker exec ai_os_api nslookup postgres
docker exec ai_os_api nslookup redis
```

## Common Causes

1. **Database connection issues** - Connection pool exhausted, slow queries, or DB overload
   - Fix: See DatabaseConnectionPoolExhausted runbook

2. **Recent deployment with bugs** - Code regression introduced in latest deploy
   - Fix: Roll back to previous version

3. **Upstream dependency failure** - , Redis, or external API unavailable
   - Fix: Restart the failing dependency

4. **Memory leak** - API process consuming increasing memory over time
   - Fix: Restart API container, investigate memory usage patterns

5. **Invalid request patterns** - Bad requests causing unhandled exceptions
   - Fix: Add input validation, check for malformed payloads

## Escalation

If error rate persists and cannot be quickly resolved:
1. Roll back to the previous known-good version
2. Enable circuit breakers for failing dependencies
3. Create incident channel and notify affected teams
4. Begin blameless post-mortem after resolution
