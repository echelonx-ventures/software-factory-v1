# Runbook: API Troubleshooting

> **Purpose:** Common API issues, diagnostic procedures, and fixes.
>
> **Last Updated:** 2026-04-28

---

## 1. API Architecture Overview

The system has three API implementations:

| API | File | Framework | Port | Purpose |
|-----|------|-----------|------|---------|
| V1 | `app.py` | Flask | 5000 | Web UI, prompt intake (legacy) |
| V2 | `api/main.py` | FastAPI | 8000 | Production REST API (PostgreSQL) |
| V3 | `v3/backend/main.py` | FastAPI | 8000 | Scheduler API (queue-based) |

Production deployments use V2/V3 FastAPI. V1 Flask is for backward compatibility.

---

## 2. Quick Health Check

```bash
# Check API health
curl -s http://localhost:8000/health | python -m json.tool

# Check API root
curl -s http://localhost:8000/ | python -m json.tool

# Check metrics
curl -s http://localhost:8000/metrics

# Check API container
docker compose ps api

# Check API logs
docker compose logs api --tail=100
```

---

## 3. Common Issues

### 3.1 API Won't Start

**Symptoms:**
- Container exits immediately
- `docker compose ps api` shows `Exit 1`

**Diagnostic Steps:**

```bash
# 1. Check container logs
docker compose logs api

# 2. Verify dependencies are healthy
docker compose ps postgres redis

# 3. Check if ports are in use
lsof -i :8000

# 4. Test database connectivity
docker compose exec api python -c "
import psycopg2
conn = psycopg2.connect('${DATABASE_URL}')
print('Connected!')
"
```

**Fixes:**

```bash
# Wait for PostgreSQL to be ready
docker compose exec postgres pg_isready

# Restart API after dependencies are healthy
docker compose restart api

# Check .env file has correct DATABASE_URL
grep DATABASE_URL ai-production-os/.env
```

### 3.2 Slow API Responses

**Symptoms:**
- Request latency > 500ms
- Grafana dashboards show elevated p95 latency

**Diagnostic Steps:**

```bash
# 1. Check Prometheus metrics
curl -s http://localhost:8000/metrics | grep -i "duration\|latency\|request"

# 2. Check database connection pool
docker compose exec postgres psql -U postgres -c "SELECT count(*) FROM pg_stat_activity WHERE datname = 'ai_os';"

# 3. Check for slow queries
docker compose exec postgres psql -U postgres -d ai_os -c "
SELECT query, calls, mean_exec_time, total_exec_time
FROM pg_stat_statements
ORDER BY mean_exec_time DESC
LIMIT 10;
"

# 4. Check Redis latency
docker compose exec redis redis-cli -a $REDIS_PASSWORD --latency
```

**Fixes:**

```bash
# Increase API worker count
# Edit api/Dockerfile CMD line:
CMD ["gunicorn", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "8", "main:app"]

# Increase database connection pool
export SQLALCHEMY_POOL_SIZE=20
export SQLALCHEMY_MAX_OVERFLOW=40

# Add indexes for slow queries
docker compose exec postgres psql -U postgres -d ai_os -c "
CREATE INDEX IF NOT EXISTS idx_projects_created_at ON projects(created_at DESC);
"
```

### 3.3 Rate Limiting Errors (HTTP 429)

**Symptoms:**
- Clients receive `429 Too Many Requests`
- API logs show `RateLimitExceeded`

**Diagnostic Steps:**

```bash
# Check rate limit configuration
docker compose logs api | grep -i "rate\|429\|limit"

# Current limits in v3/backend/main.py:
# - Root: 20/minute
# - Health: 20/minute
# - Meta: 20/minute
# - Analyze: 5/minute
# - Schedule: 5/minute
# - Queue: 20/minute
```

**Fixes:**

```bash
# Increase rate limits (edit v3/backend/main.py):
# @limiter.limit("20/minute") -> @limiter.limit("60/minute")

# For authenticated users, consider per-user rate limits:
# @limiter.limit("60/minute", key_func=get_user_identifier)
```

### 3.4 Authentication Failures

**Symptoms:**
- `401 Unauthorized` on protected endpoints
- JWT token validation errors

**Diagnostic Steps:**

```bash
# Check auth dependency
docker compose logs api | grep -i "auth\|unauthorized\|401"

# Test token validation
curl -s -H "Authorization: Bearer YOUR_JWT_TOKEN" http://localhost:8000/meta | python -m json.tool
```

**Fixes:**

```bash
# Check JWT secret is set
grep JWT ai-production-os/.env

# Verify user exists in database
docker compose exec postgres psql -U postgres -d ai_os -c "SELECT id, email, role, status FROM users LIMIT 5;"

# Check sessions table
docker compose exec postgres psql -U postgres -d ai_os -c "SELECT count(*) FROM sessions WHERE expires_at > NOW();"
```

### 3.5 CORS Errors

**Symptoms:**
- Browser console shows CORS policy errors
- Preflight OPTIONS requests fail

**Diagnostic Steps:**

```bash
# Check CORS configuration
grep -A10 "CORS_ORIGINS" ai-production-os/.env

# Default origins: http://localhost:3000,http://localhost:5000
```

**Fixes:**

```bash
# Add your frontend origin to CORS_ORIGINS
export CORS_ORIGINS="http://localhost:3000,http://localhost:5000,https://your-domain.com"
docker compose restart api
```

### 3.6 Memory Leaks

**Symptoms:**
- API container memory grows over time
- Container hit memory limit (512M)

**Diagnostic Steps:**

```bash
# Check container memory usage
docker stats api --no-stream

# Check Python memory usage
docker compose exec api python -c "
import psutil
import os
process = psutil.Process(os.getpid())
print(f'Memory: {process.memory_info().rss / 1024 / 1024:.1f} MB')
"
```

**Fixes:**

```bash
# Restart API periodically (temporary fix)
docker compose restart api

# Increase memory limit in docker-compose.yml
# api.deploy.resources.limits.memory: 1G

# Check for unclosed connections, large response payloads
docker compose logs api | grep -i "memory\|leak\|OOM"
```

---

## 4. Endpoint Verification

### 4.1 V2 API Endpoints

```bash
# Health check
curl -s http://localhost:8000/health

# Root (factory status)
curl -s http://localhost:8000/

# Metrics (Prometheus)
curl -s http://localhost:8000/metrics

# Outputs (requires auth)
curl -s -H "Authorization: Bearer TOKEN" http://localhost:8000/outputs
```

### 4.2 V3 Scheduler Endpoints

```bash
# Health check
curl -s http://localhost:8000/health

# Meta (models and types)
curl -s -H "Authorization: Bearer TOKEN" http://localhost:8000/meta

# Analyze prompt
curl -s -X POST http://localhost:8000/analyze \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Build a SaaS CRM with payments"}'

# Schedule job
curl -s -X POST http://localhost:8000/schedule \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "project_name": "My Project",
    "run_mode": "production",
    "prompt": "Build a SaaS CRM",
    "jobs": [{"seq": 1, "module": "planner", "model": "phi4"}]
  }'

# List queue
curl -s -H "Authorization: Bearer TOKEN" http://localhost:8000/queue
```

### 4.3 V1 Flask Endpoints (Legacy)

```bash
# Web UI
curl -s http://localhost:5000/

# Generate graph
curl -s -X POST http://localhost:5000/api/generate \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Build a web app"}'

# Queue job
curl -s -X POST http://localhost:5000/api/queue \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Build a web app"}'
```

---

## 5. Performance Benchmarks

### 5.1 Expected Latency

| Endpoint | Target p50 | Target p95 | Method |
|----------|-----------|-----------|--------|
| GET /health | < 10ms | < 50ms | GET |
| GET /meta | < 50ms | < 200ms | GET |
| POST /analyze | < 100ms | < 500ms | POST |
| POST /schedule | < 200ms | < 1s | POST |
| GET /queue | < 100ms | < 500ms | GET |
| GET /outputs | < 100ms | < 500ms | GET |

### 5.2 Load Testing

```bash
# Install hey for load testing
go install github.com/rakyll/hey@latest

# Test health endpoint (1000 requests, 50 concurrent)
hey -n 1000 -c 50 http://localhost:8000/health

# Test analyze endpoint
hey -n 100 -c 10 -m POST -D - -u http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -h "Authorization: Bearer TOKEN"
```

---

## 6. Emergency Procedures

### 6.1 API Unresponsive

```bash
# Check if container is running
docker compose ps api

# Check for OOM
docker inspect api | grep -i "oom\|memory"

# Force restart
docker compose restart api

# Check for hanging requests
docker compose exec api ps aux
```

### 6.2 Database Connection Exhaustion

```bash
# Check active connections
docker compose exec postgres psql -U postgres -c "
SELECT state, count(*) FROM pg_stat_activity
WHERE datname = 'ai_os' GROUP BY state;
"

# Kill idle connections
docker compose exec postgres psql -U postgres -c "
SELECT pg_terminate_backend(pid) FROM pg_stat_activity
WHERE datname = 'ai_os' AND state = 'idle'
AND state_change < NOW() - INTERVAL '5 minutes';
"
```

### 6.3 Rollback to Previous Version

```bash
# If a new API version causes issues
git checkout <previous-commit>
docker compose build api
docker compose up -d api
```
