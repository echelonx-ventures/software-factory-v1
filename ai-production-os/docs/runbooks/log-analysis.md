# Runbook: Log Analysis

> **Purpose:** How to analyze logs from all services for debugging and monitoring.
>
> **Last Updated:** 2026-04-28

---

## 1. Log Sources

| Service | Log Format | Location | Key Fields |
|---------|-----------|----------|------------|
| API (V2/V3) | JSON (structlog) | Docker stdout | `event`, `level`, `timestamp` |
| Worker Pool | JSON (structlog) | Docker stdout | `worker_id`, `job_id`, `module`, `model`, `duration_ms` |
| PostgreSQL | Text | Docker stdout | `LOG`, `ERROR`, `STATEMENT` |
| Redis | Text | Docker stdout | `#`, `*` |
| Prometheus | Text | Docker stdout | `level`, `ts`, `caller` |
| Grafana | Text | Docker stdout | `t=`, `level=`, `msg=` |

---

## 2. Docker Log Commands

### 2.1 View Logs

```bash
# All services (last 100 lines)
docker compose logs --tail=100

# Specific service
docker compose logs api --tail=200
docker compose logs worker --tail=200
docker compose logs postgres --tail=100

# Follow logs in real-time
docker compose logs -f worker
docker compose logs -f api

# Since a specific time
docker compose logs --since 1h worker
docker compose logs --since 2026-04-28T10:00:00 worker
```

### 2.2 Filter Logs

```bash
# Errors only
docker compose logs worker 2>&1 | grep "ERROR"

# Specific job
docker compose logs worker 2>&1 | grep "abc12345"

# Job lifecycle events
docker compose logs worker 2>&1 | grep "job_start\|job_complete\|job_failed"

# Model execution
docker compose logs worker 2>&1 | grep "model_success\|model_timeout\|model_error"

# API request patterns
docker compose logs api 2>&1 | grep "GET\|POST"
```

---

## 3. Structured Log Analysis

### 3.1 Worker Logs (JSON)

Workers output structured JSON via `structlog`. Parse with `jq`:

```bash
# Save worker logs to file
docker compose logs worker > worker.log

# Extract specific fields
cat worker.log | python -c "
import sys, json
for line in sys.stdin:
    try:
        # structlog output may be embedded in Docker log format
        # Extract JSON portion
        idx = line.index('{')
        data = json.loads(line[idx:])
        print(f'{data.get(\"worker_id\", \"?\")} | {data.get(\"event\", \"?\")} | job={data.get(\"job_id\", \"?\")}')
    except (ValueError, json.JSONDecodeError):
        pass
"

# Count events by type
cat worker.log | python -c "
import sys, json
from collections import Counter
counter = Counter()
for line in sys.stdin:
    try:
        idx = line.index('{')
        data = json.loads(line[idx:])
        counter[data.get('event', 'unknown')] += 1
    except (ValueError, json.JSONDecodeError):
        pass
for event, count in counter.most_common():
    print(f'{count:5d} {event}')
"
```

### 3.2 Key Log Events

**Worker Events:**

| Event | Level | Description |
|-------|-------|-------------|
| `worker_starting` | INFO | Worker pool starting |
| `worker_ready` | INFO | Pool started and waiting for jobs |
| `job_dequeued` | INFO | Job picked from queue |
| `job_start` | INFO | Job execution started |
| `module_start` | INFO | Module execution started |
| `model_success` | INFO | Model call completed successfully |
| `model_timeout` | ERROR | Model call exceeded timeout |
| `model_error` | ERROR | Model call failed |
| `module_complete` | INFO | Module finished |
| `module_failed` | ERROR | Module failed |
| `job_complete` | INFO | Job finished (all modules) |
| `job_failed` | ERROR | Job failed |
| `job_moved_to_dlq` | ERROR | Job sent to dead-letter queue |
| `job_requeued` | INFO | Job retried |
| `llm_cache_hit` | INFO | Cached response returned |
| `pool_stopping` | INFO | Graceful shutdown started |

**API Events:**

| Event | Level | Description |
|-------|-------|-------------|
| `root_accessed` | INFO | Root endpoint hit |
| `outputs_accessed` | INFO | Outputs endpoint hit |
| `job_scheduled` | INFO | Job queued for processing |
| `factory_v2_root` | INFO | V2 API root hit |

---

## 4. Event Log File

The V1 system writes a simple event log to `logs/events.log`:

```bash
# View event log
cat logs/events.log

# Format: QUEUED {job_id} {project_name}
# Example: QUEUED abc12345 My Project

# Count events
wc -l logs/events.log

# Recent events
tail -20 logs/events.log

# Events by status
grep -c "QUEUED" logs/events.log
```

---

## 5. Output Analysis

### 5.1 Check Generated Outputs

```bash
# List all job outputs
ls -la outputs/

# List outputs for a specific job
ls -la outputs/abc12345/

# View a generated output
cat outputs/abc12345/01_planner.md

# Check output file sizes
find outputs/ -name "*.md" -exec wc -l {} \; | sort -rn | head -20
```

### 5.2 Output Quality Check

```bash
# Run quality scoring
python quality/score.py outputs/abc12345/02_database.sql backend

# Run ANSI cleaner
python quality/clean.py outputs/abc12345/
```

---

## 6. Log Aggregation (Planned)

### 6.1 Future: Loki/ELK Stack

When deploying log aggregation:

```yaml
# docker-compose.yml addition
  loki:
    image: grafana/loki:latest
    ports:
      - "3100:3100"
    volumes:
      - ./infra/loki.yml:/etc/loki/local-config.yaml:ro

  fluent-bit:
    image: grafana/fluent-bit-plugin-loki:latest
    environment:
      LOKI_URL: http://loki:3100/loki/api/v1/push
    volumes:
      - ./infra/fluent-bit.conf:/fluent-bit/etc/fluent-bit.conf:ro
```

### 6.2 LogQL Queries (Loki)

```logql
# Worker errors in last hour
{job="worker"} |= "ERROR" | line_format "{{.level}} {{.msg}}" | _total > 0

# Job completion times
{job="worker"} |= "job_complete" | json | line_format "{{.job_id}} {{.status}}"

# API response patterns
{job="api"} |= "request" | json | line_format "{{.method}} {{.path}} {{.status_code}}"
```

---

## 7. Metrics from Logs

### 7.1 Calculate Metrics Manually

```bash
# Average model execution time (from worker logs)
docker compose logs worker 2>&1 | grep "model_success" | \
  python -c "
import sys, json
times = []
for line in sys.stdin:
    try:
        idx = line.index('{')
        data = json.loads(line[idx:])
        times.append(data.get('duration_ms', 0))
    except: pass
if times:
    print(f'Avg: {sum(times)/len(times):.0f}ms, Min: {min(times)}ms, Max: {max(times)}ms, Count: {len(times)}')
"

# Job success rate
docker compose logs worker 2>&1 | \
  python -c "
import sys
done = sum(1 for l in sys.stdin if 'job_complete' in l and '\"done\"' in l)
failed = sum(1 for l in sys.stdin if 'job_failed' in l)
total = done + failed
print(f'Success: {done}/{total} ({done/total*100:.1f}%)' if total > 0 else 'No jobs found')
"

# Queue processing rate (jobs per minute)
docker compose logs worker 2>&1 | grep "job_complete" | \
  python -c "
import sys
count = sum(1 for _ in sys.stdin)
print(f'Jobs completed: {count}')
"
```

---

## 8. Log Retention

### 8.1 Docker Log Rotation

Configure log rotation in `daemon.json`:

```json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
```

### 8.2 Application Log Cleanup

```bash
# Clean old output directories
find outputs/ -maxdepth 1 -type d -mtime +90 -exec rm -rf {} \;

# Clean old logs
find logs/ -name "*.log" -mtime +30 -delete

# Archive old outputs
tar czf outputs_archive_$(date +%Y%m%d).tar.gz outputs/
rm -rf outputs/*
```
