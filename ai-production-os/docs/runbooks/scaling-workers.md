# Runbook: Scaling Workers

> **Purpose:** How to scale worker count based on queue depth and system resources.
>
> **Last Updated:** 2026-04-28

---

## 1. Scaling Decision Matrix

| Queue Depth | Active Workers | Action |
|-------------|---------------|--------|
| < 5 | >= 3 | No action needed |
| 5-20 | < 3 | Increase WORKER_COUNT to 5 |
| 20-50 | < 5 | Increase WORKER_COUNT to 8 |
| 50-100 | < 8 | Add worker replicas or increase to 12 |
| > 100 | Any | Scale to Kubernetes HPA or add nodes |

---

## 2. Scaling Worker Threads (Single Node)

### 2.1 Current Configuration

```bash
# Check current worker count
docker compose exec worker env | grep WORKER_COUNT

# Check active workers
curl -s http://localhost:9001/health | python -m json.tool

# Check queue depth
curl -s http://localhost:9091/metrics | grep worker_queue_depth
```

### 2.2 Increase Worker Threads

```bash
# Set new worker count
export WORKER_COUNT=6

# Restart workers to apply
docker compose restart worker

# Verify new count
docker compose exec worker env | grep WORKER_COUNT
curl -s http://localhost:9001/health | python -c "import sys, json; d=json.load(sys.stdin); print(f'Configured: {d[\"configured_workers\"]}, Active: {d[\"active_workers\"]}')"
```

### 2.3 Decrease Worker Threads

```bash
export WORKER_COUNT=2
docker compose restart worker
```

### 2.4 Thread Count Guidelines

| Resource | Max Threads |
|----------|------------|
| 2 CPU cores | 2-4 threads |
| 4 CPU cores | 4-6 threads |
| 8 CPU cores | 6-12 threads |
| 16+ CPU cores | 12-20 threads |

**Note:** Each worker thread blocks on model execution ( subprocess). CPU cores are not the limiting factor; GPU memory and  concurrency are.

---

## 3. Scaling Worker Replicas (Docker Compose)

### 3.1 Current Replicas

```bash
# Check current replica count
docker compose ps worker
```

### 3.2 Scale Up Replicas

Edit `docker-compose.prod.yml`:

```yaml
worker:
  deploy:
    replicas: 6  # Increase from 3
```

Then:

```bash
docker compose -f docker-compose.prod.yml up -d --scale worker=6
```

### 3.3 Verify Replicas

```bash
docker compose ps worker

# Each replica has its own health check
curl -s http://localhost:9001/health
curl -s http://localhost:9002/health  # Second replica (different port)
```

---

## 4. Monitoring Scaling Effects

### 4.1 Key Metrics

```bash
# Queue depth (should decrease as workers increase)
curl -s http://localhost:9091/metrics | grep worker_queue_depth

# Active workers (should increase)
curl -s http://localhost:9091/metrics | grep worker_pool_active

# DLQ depth (should not increase)
curl -s http://localhost:9091/metrics | grep worker_dlq_depth

# Cache hit rate (should remain stable)
curl -s http://localhost:9091/metrics | grep llm_cache_hit_rate
```

### 4.2 Grafana Dashboard Queries

```promql
# Queue depth trend
worker_queue_depth

# Active workers over time
rate(worker_pool_active[5m])

# Job completion rate
rate(llm_cache_hits[5m])

# DLQ growth rate
rate(worker_dlq_depth[5m])
```

---

## 5. GPU Scaling

### 5.1 GPU Resource Constraints

When scaling workers, GPU memory is often the bottleneck:

| Model | VRAM Required | Concurrent Instances |
|-------|--------------|---------------------|
| phi4 | ~4 GB | 2 per 16GB GPU |
| codestral | ~8 GB | 1 per 16GB GPU |
| qwen3-coder-next | ~8 GB | 1 per 16GB GPU |
| deepseek-coder:6.7b | ~6 GB | 2 per 16GB GPU |
| llama3:8b | ~5 GB | 2 per 16GB GPU |
| gemma4 | ~4 GB | 3 per 16GB GPU |

### 5.2 GPU Partitioning

```bash
# Run  on specific GPU
CUDA_VISIBLE_DEVICES=0  serve &
CUDA_VISIBLE_DEVICES=1  serve --port 11435 &

# Configure workers to use specific  instance
export MODEL_HOST=http://localhost:11434  # Worker group 1
export MODEL_HOST=http://localhost:11435  # Worker group 2
```

### 5.3 GPU Monitoring

```bash
# Check GPU usage
nvidia-smi

# Monitor GPU memory
watch -n 2 nvidia-smi

# Check  processes
ps aux | grep 
```

---

## 6. Scaling to Kubernetes (Future)

### 6.1 HPA Configuration

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: worker-hpa
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: worker
  minReplicas: 3
  maxReplicas: 20
  metrics:
  - type: Pods
    pods:
      metric:
        name: worker_queue_depth
      target:
        type: AverageValue
        averageValue: "10"
```

### 6.2 KEDA Scaling (Event-Driven)

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: worker-scaler
spec:
  scaleTargetRef:
    name: worker
  triggers:
  - type: redis-list
    metadata:
      redisAddress: redis:6379
      listName: worker:job_queue
      listLength: "10"
      password: ${REDIS_PASSWORD}
```

---

## 7. Rollback Procedure

If scaling causes issues (OOM, GPU contention, increased error rate):

```bash
# Decrease worker count
export WORKER_COUNT=3
docker compose restart worker

# Or reduce replicas
docker compose -f docker-compose.prod.yml up -d --scale worker=3

# Check for increased error rate
docker compose logs worker | grep -c "ERROR"

# Check DLQ depth
curl -s http://localhost:9091/metrics | grep worker_dlq_depth
```
