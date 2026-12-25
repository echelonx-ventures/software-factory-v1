# Runbook: QueueDepthCritical

**Alert:** `QueueDepthCritical`
**Severity:** Critical
**Expression:** `ai_os_queue_depth > 100` for 5 minutes

## Summary

The build job queue has accumulated more than 100 pending jobs for over 5 minutes. Workers are unable to process jobs fast enough, leading to growing backlog and potential SLA violations.

## Immediate Actions

### 1. Check current queue state

```bash
# Check queue depth
curl -s 'http://localhost:9090/api/v1/query?query=ai_os_queue_depth' | python3 -m json.tool

# Check active builds
curl -s 'http://localhost:9090/api/v1/query?query=ai_os_active_builds' | python3 -m json.tool

# Check Redis queue lengths
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LLEN build_queue
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LLEN dead_letter_queue
```

### 2. Scale up workers

```bash
# Current worker count
docker ps --filter "name=ai_os_worker" --format "table {{.Names}}\t{{.Status}}"

# Scale workers up (from default 3 to 6)
cd /Users/bipin/projects/software-factory-v1/ai-production-os
docker-compose up -d --scale worker=6

# Verify new workers are running
docker ps --filter "name=ai_os_worker" --format "table {{.Names}}\t{{.Status}}"
```

### 3. Check model availability

```bash
# Verify  is serving models
curl -s http://localhost:11434/api/tags | python3 -m json.tool

# Check if models are loaded in memory
curl -s http://localhost:11434/api/ps | python3 -m json.tool

# Test model inference directly
curl -s -X POST http://localhost:11434/api/generate \
  -d '{"model": "llama3:8b", "prompt": "test", "stream": false, "options": {"num_predict": 1}}'
```

### 4. Check Dead Letter Queue for stuck jobs

```bash
# Check DLQ size
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LLEN dead_letter_queue

# Peek at DLQ entries
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LRANGE dead_letter_queue 0 10

# Check if DLQ jobs share a common failure pattern
docker exec ai_os_redis redis-cli -a $REDIS_PASSWORD LRANGE dead_letter_queue 0 100 \
  | grep -o '"model":"[^"]*"' | sort | uniq -c | sort -rn
```

### 5. Check worker processing speed

```bash
# Query build duration from Prometheus
curl -s 'http://localhost:9090/api/v1/query?query=rate(ai_os_model_inference_duration_seconds_sum[5m]) / rate(ai_os_model_inference_duration_seconds_count[5m])' | python3 -m json.tool

# Check worker CPU/memory
docker stats --no-stream $(docker ps --filter "name=ai_os_worker" -q)

# Check worker logs for slow processing
docker logs --tail 50 ai_os_worker_1 2>&1 | grep -i "slow\|timeout\|inference"
```

## Common Causes

1. **Model inference is slow** - GPU memory pressure or model unloading
   - Check: `curl -s http://localhost:11434/api/ps`
   - Fix: Preload models, increase GPU memory, or add more workers

2. **Workers are OOM-killed** - Not enough memory per worker
   - Check: `docker inspect ai_os_worker_* --format='{{.Name}} OOMKilled={{.State.OOMKilled}}'`
   - Fix: Increase `deploy.resources.limits.memory` in docker-compose.yml

3. **Model crashes / errors** - Invalid model response or timeout
   - Check: `docker logs ai_os_worker_* 2>&1 | grep -i "error\|exception\|timeout" | tail -20`
   - Fix: Restart worker, check model configuration

4. **Too many incoming jobs** - Traffic spike exceeds processing capacity
   - Check: `curl -s 'http://localhost:9090/api/v1/query?query=rate(ai_os_build_jobs_total[5m])'`
   - Fix: Scale workers, add rate limiting on API

## Escalation

If queue depth continues to grow after scaling:
1. Consider rejecting new build requests (return 503) to prevent further backlog
2. Check if the model service () needs more resources or a restart
3. Evaluate if the queue has unprocessable jobs (poison pills) in the DLQ
4. Page on-call if this affects customer-facing SLAs
