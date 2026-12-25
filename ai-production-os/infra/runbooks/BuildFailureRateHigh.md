# Runbook: BuildFailureRateHigh

**Alert:** `BuildFailureRateHigh`
**Severity:** Critical
**Expression:** `rate(ai_os_build_jobs_total{status="failed"}[5m]) / rate(ai_os_build_jobs_total[5m]) > 0.2` for 5 minutes

## Summary

More than 20% of build jobs are failing over the last 5 minutes. This indicates a systemic issue with the build pipeline.

## Immediate Actions

### 1. Check current failure rate and affected modules

```bash
# Query Prometheus for failure rate by module
curl -s 'http://localhost:9090/api/v1/query?query=rate(ai_os_build_jobs_total{status="failed"}[5m])' | python3 -m json.tool

# Query for failure rate by status
curl -s 'http://localhost:9090/api/v1/query?query=sum(rate(ai_os_build_jobs_total[5m])) by (status)' | python3 -m json.tool
```

### 2. Check  model availability

```bash
# Check if  is responding
curl -s http://localhost:11434/api/tags | python3 -m json.tool

# Check  container logs
docker logs --tail 50 ai_os_ 2>&1

# Check if models are loaded
docker exec ai_os_worker curl -s http://:11434/api/tags | python3 -m json.tool

# Verify model inference from a worker container
docker exec ai_os_worker curl -s -X POST http://:11434/api/generate \
  -d '{"model": "llama3:8b", "prompt": "test", "stream": false}'
```

### 3. Check the job queue

```bash
# Check current queue depth
curl -s 'http://localhost:9090/api/v1/query?query=ai_os_queue_depth' | python3 -m json.tool

# Check active builds
curl -s 'http://localhost:9090/api/v1/query?query=ai_os_active_builds' | python3 -m json.tool

# Check Redis for stuck jobs
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LLEN build_queue
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LLEN dead_letter_queue
```

### 4. Check worker health

```bash
# Check worker health endpoint
curl -s http://localhost:9001/health | python3 -m json.tool

# Check worker metrics
curl -s http://localhost:9091/metrics | grep -E "(build_jobs|error|queue)"

# Check all worker container status
docker ps --filter "name=ai_os_worker" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# Check worker logs for errors
docker logs --tail 100 ai_os_worker 2>&1 | grep -i "error\|exception\|fail"
```

### 5. Restart workers if needed

```bash
# Restart a specific worker
docker restart ai_os_worker_1

# Restart all workers (do rolling restart, not all at once)
for i in 1 2 3; do
  docker restart ai_os_worker_$i
  sleep 15
done

# Verify workers came back
docker ps --filter "name=ai_os_worker"
```

## Common Causes

1. ** model unloaded** - Models may have been evicted from GPU memory
   - Fix: Reload model: `curl -X POST http://localhost:11434/api/generate -d '{"model": "llama3:8b", "prompt": "hi", "stream": false}'`

2. **Worker crashed** - Check for Python exceptions in worker logs
   - Fix: Restart the failed worker

3. **Queue backlog** - Too many queued jobs causing timeouts
   - Fix: Scale up workers or investigate why jobs are slow

4. **Memory pressure** - Workers OOM-killed
   - Fix: Increase worker memory limits in docker-compose.yml

## Escalation

If failure rate persists after restarts:
1. Check for recent code changes to workers or model router
2. Verify all models in ALLOWED_MODELS are available
3. Check Dead Letter Queue for patterns in failed jobs
4. Consider draining the queue temporarily to prevent cascading failures
