# Runbook: ServiceDown

**Alert:** `ServiceDown`
**Severity:** Critical
**Expression:** `up == 0` for 1 minute

## Summary

A monitored service has stopped responding to Prometheus scrape requests for over 1 minute.

## Immediate Actions

### 1. Identify the affected service

```bash
# Check Prometheus UI or run query
curl -s 'http://localhost:9090/api/v1/query?query=up==0' | python3 -m json.tool

# Find the container name from the instance label
export INSTANCE=<from alert>  # e.g., "api:8000"
```

### 2. Check container status

```bash
# From the host, check Docker container state
cd /Users/bipin/projects/software-factory-v1/ai-production-os
docker ps -a --filter "name=ai_os"

# Check specific container status
docker inspect ai_os_${SERVICE_NAME} --format='{{.State.Status}}'
```

### 3. Review container logs

```bash
# Get last 100 lines of logs
docker logs --tail 100 ai_os_${SERVICE_NAME} 2>&1

# Stream live logs if container is restarting
docker logs -f --tail 200 ai_os_${SERVICE_NAME} 2>&1

# Check for OOM kills
docker inspect ai_os_${SERVICE_NAME} --format='{{.State.OOMKilled}}'
```

### 4. Restart the service

```bash
# Attempt graceful restart
docker restart ai_os_${SERVICE_NAME}

# Verify it comes back up
docker ps --filter "name=ai_os_${SERVICE_NAME}"
sleep 10 && docker inspect ai_os_${SERVICE_NAME} --format='{{.State.Health.Status}}'
```

### 5. If restart fails, check dependencies

```bash
# Check if database is reachable
docker exec ai_os_${SERVICE_NAME} ping -c 1 postgres

# Check if Redis is reachable
docker exec ai_os_${SERVICE_NAME} ping -c 1 redis

# Check database health
docker exec ai_os_pg pg_isready -U $POSTGRES_USER

# Check Redis health
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD ping
```

### 6. If container won't start, inspect image

```bash
# Check container logs for startup errors
docker logs ai_os_${SERVICE_NAME} 2>&1 | head -50

# Check for port conflicts
docker port ai_os_${SERVICE_NAME}
ss -tlnp | grep <PORT>

# Check resource limits
docker stats ai_os_${SERVICE_NAME} --no-stream
```

## Escalation

If the service remains down after restart:
1. Check recent deployments for breaking changes
2. Roll back to previous container image if applicable
3. Page the on-call engineer if this is a production service
4. Create incident channel and begin post-mortem process

## Prevention

- Review resource limits in docker-compose.yml
- Add health check dependencies (`depends_on` with `condition: service_healthy`)
- Ensure all environment variables are set correctly
- Verify network connectivity between services
- Check disk space: `df -h`
