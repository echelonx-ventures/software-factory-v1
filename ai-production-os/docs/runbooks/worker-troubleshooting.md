# Runbook: Worker Troubleshooting

> **Purpose:** Common worker issues, diagnostic procedures, and fixes.
>
> **Last Updated:** 2026-04-28

---

## 1. Worker Architecture Overview

The worker system consists of:

- **Worker Pool** (`workers/worker_pool.py`): Manages N worker threads (default 3).
- **Distributed Queue** (`workers/distributed_queue.py`): Redis-backed job queue with in-memory fallback.
- **Worker Engine** (`workers/worker_engine.py`): Executes individual jobs with model routing, caching, and retry.
- **Dead Letter Queue** (`workers/dead_letter.py`): Failed jobs that exhausted retries.
- **Model Cache** (`workers/model_cache.py`): Redis-backed LLM response cache (24h TTL).
- **Health Server**: HTTP endpoint on port 9001 for health checks.
- **Metrics Server**: HTTP endpoint on port 9091 for Prometheus metrics.

---

## 2. Quick Health Check

```bash
# Check worker health endpoint
curl -s http://localhost:9001/health | python -m json.tool

# Check metrics endpoint
curl -s http://localhost:9091/metrics

# Check container status
docker compose ps worker

# Check worker logs
docker compose logs worker --tail=100
```

### Health Response Format

```json
{
    "status": "healthy",
    "active_workers": 2,
    "configured_workers": 3,
    "workers": {
        "worker-0": {"status": "running", "current_job": "abc123", "last_seen": 1714291200.0},
        "worker-1": {"status": "idle", "last_seen": 1714291200.0},
        "worker-2": {"status": "running", "last_seen": 1714291200.0}
    }
}
```

---

## 3. Common Issues

### 3.1 Workers Not Picking Up Jobs

**Symptoms:**
- Queue depth increases (`worker_queue_depth` metric grows)
- `active_workers` stays at 0 in health check
- Jobs remain in `queue/` directory with status `queued`

**Diagnostic Steps:**

```bash
# 1. Check if workers are running
docker compose ps worker

# 2. Check Redis connectivity
docker compose exec worker python -c "from workers.distributed_queue import is_redis_available; print('Redis available:', is_redis_available())"

# 3. Check queue depth
curl -s http://localhost:9091/metrics | grep worker_queue_depth

# 4. Check worker logs for errors
docker compose logs worker | grep -i "error\|exception\|connection"

# 5. Check if jobs are in the queue
ls -la queue/*.json | head -20
cat queue/*.json | python -m json.tool | grep '"status"'
```

**Fixes:**

```bash
# Restart workers
docker compose restart worker

# Check Redis password
docker compose exec redis redis-cli -a $REDIS_PASSWORD ping

# Verify environment variables
docker compose exec worker env | grep REDIS
docker compose exec worker env | grep DATABASE
```

### 3.2 Jobs Stuck in "running" State

**Symptoms:**
- Jobs show status `running` but no progress
- Worker `active_workers` count is non-zero but queue depth doesn't decrease

**Diagnostic Steps:**

```bash
# Check running jobs in Redis
docker compose exec redis redis-cli -a $REDIS_PASSWORD HGETALL worker:running

# Check worker thread health
curl -s http://localhost:9001/health | python -m json.tool | grep -A5 "status"

# Check for zombie processes in worker container
docker compose exec worker ps aux
```

**Fixes:**

```bash
# Clear stuck jobs from running set
docker compose exec redis redis-cli -a $REDIS_PASSWORD DEL worker:running

# Restart workers (they will re-dequeue)
docker compose restart worker

# If  subprocess is stuck, kill it
docker compose exec worker pkill -f " run"
```

### 3.3 Model Execution Failures

**Symptoms:**
- Jobs fail with model-related errors
- `model_timeout` or `model_error` in worker logs
- Jobs moved to DLQ

**Diagnostic Steps:**

```bash
# Check if  is running
 list

# Test a model call directly
 run llama3:8b "Hello"

# Check worker logs for model errors
docker compose logs worker | grep "model_"

# Check allowed models configuration
docker compose exec worker env | grep ALLOWED_MODELS
```

**Fixes:**

```bash
# Pull missing model
 pull phi4
 pull codestral
 pull qwen3-coder-next

# Restart  if unresponsive
systemctl restart    # Linux
brew services restart   # macOS

# Update ALLOWED_MODELS if needed
export ALLOWED_MODELS="llama3:8b,phi4,codestral,qwen3-coder-next,deepseek-coder,deepseek-coder:6.7b"
docker compose restart worker
```

### 3.4 High DLQ Depth

**Symptoms:**
- `worker_dlq_depth` metric is increasing
- Jobs are not completing despite retries

**Diagnostic Steps:**

```bash
# Check DLQ depth
curl -s http://localhost:9091/metrics | grep worker_dlq_depth

# List DLQ entries
docker compose exec redis redis-cli -a $REDIS_PASSWORD LRANGE worker:dlq 0 10

# Check error messages
docker compose exec redis redis-cli -a $REDIS_PASSWORD LRANGE worker:dlq 0 5 | python -m json.tool
```

**Fixes:**

```bash
# Requeue a specific job
docker compose exec worker python -c "
from workers.dead_letter import retry_job
print(retry_job('job-id-here'))
"

# Purge DLQ (after fixing the root cause)
docker compose exec worker python -c "
from workers.dead_letter import purge_dlq
print('Purged:', purge_dlq(), 'entries')
"

# Check root cause in logs
docker compose logs worker | grep "dlq\|failed" | tail -50
```

### 3.5 Redis Connection Issues

**Symptoms:**
- Workers log Redis connection errors
- Fallback mode activated (in-memory queue)
- Workers can't share state

**Diagnostic Steps:**

```bash
# Test Redis connectivity from worker
docker compose exec worker python -c "
import redis
r = redis.Redis.from_url('redis://:\$REDIS_PASSWORD@redis:6379/0')
print('PONG:', r.ping())
"

# Check Redis is reachable on the network
docker compose exec worker ping redis

# Check Redis logs
docker compose logs redis | tail -20
```

**Fixes:**

```bash
# Restart Redis
docker compose restart redis

# Verify password is correct
docker compose exec redis redis-cli -a $REDIS_PASSWORD ping

# Check Redis memory usage
docker compose exec redis redis-cli -a $REDIS_PASSWORD INFO memory

# If Redis is OOM, increase memory limit or flush
docker compose exec redis redis-cli -a $REDIS_PASSWORD CONFIG SET maxmemory-policy allkeys-lru
```

### 3.6 High Cache Miss Rate

**Symptoms:**
- `llm_cache_hit_rate` metric is low (<20%)
- Workers making excessive  calls
- High GPU utilization

**Diagnostic Steps:**

```bash
# Check cache stats
curl -s http://localhost:9091/metrics | grep llm_cache
```

**Fixes:**

```bash
# This is typically expected behavior for unique prompts
# If hit rate is unexpectedly low, check TTL
docker compose exec worker python -c "
from workers.model_cache import CACHE_TTL
print('Cache TTL:', CACHE_TTL, 'seconds')
"

# Ensure same prompts are being sent (check for prompt variations)
docker compose logs worker | grep "model_success" | awk '{print $NF}' | sort | uniq -c | sort -rn | head -20
```

---

## 4. Performance Tuning

### 4.1 Worker Count

```bash
# Current worker count
docker compose exec worker env | grep WORKER_COUNT

# Change worker count
export WORKER_COUNT=5
docker compose restart worker
```

**Guidelines:**
- Start with 3 workers (default)
- Increase if queue depth consistently > 10
- Do not exceed available CPU cores
- GPU-bound workloads: match workers to GPU count

### 4.2 Model Timeout

```bash
# Current timeout
docker compose exec worker env | grep MODEL_TIMEOUT

# Increase timeout for large models
export MODEL_TIMEOUT=480  # 8 minutes
docker compose restart worker
```

### 4.3 Queue Polling Interval

```bash
# Current interval
docker compose exec worker env | grep POLL_INTERVAL

# Decrease for lower latency (increases Redis load)
export WORKER_POLL_INTERVAL=1.0
docker compose restart worker
```

---

## 5. Scaling Workers

### 5.1 Scale Worker Replicas (Docker Compose)

Edit `docker-compose.prod.yml`:

```yaml
worker:
  deploy:
    replicas: 6  # Increase from 3
```

```bash
docker compose -f docker-compose.prod.yml up -d --scale worker=6
```

### 5.2 Scale Worker Threads

```bash
export WORKER_COUNT=6
docker compose restart worker
```

### 5.3 Scale  Instances

For GPU-bound workloads, run multiple  instances on different GPUs:

```bash
# On GPU 0
CUDA_VISIBLE_DEVICES=0  serve &

# On GPU 1
CUDA_VISIBLE_DEVICES=1  serve &

# Configure workers to use different  endpoints
export MODEL_HOST=http://localhost:11434  # GPU 0
export MODEL_HOST=http://localhost:11435  # GPU 1
```

---

## 6. Log Analysis

### 6.1 Worker Log Patterns

```bash
# Job lifecycle
docker compose logs worker | grep "job_start\|job_complete\|job_failed"

# Model execution
docker compose logs worker | grep "model_success\|model_timeout\|model_error"

# Cache performance
docker compose logs worker | grep "llm_cache_hit\|llm_cache_miss"

# Error summary
docker compose logs worker | grep -c "ERROR"

# Recent errors
docker compose logs worker | grep "ERROR" | tail -30
```

### 6.2 Structured Log Fields

Workers use `structlog` with JSON output. Key fields:

| Field | Example | Description |
|-------|---------|-------------|
| `worker_id` | `worker-0` | Thread identifier |
| `job_id` | `abc12345` | Current job identifier |
| `module` | `backend` | Module being processed |
| `model` | `codestral` | Model being used |
| `duration_ms` | 15234 | Execution time in milliseconds |
| `status` | `done`/`partial`/`failed` | Job completion status |
