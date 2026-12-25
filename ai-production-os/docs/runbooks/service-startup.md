# Runbook: Service Startup

> **Purpose:** How to start all services in development, staging, and production environments.
>
> **Last Updated:** 2026-04-28

---

## 1. Prerequisites

Before starting any services, verify the following:

```bash
# Check Docker and Docker Compose are installed
docker --version
docker compose version

# Check  is running (required for workers)
 list

# Verify environment variables
cat ai-production-os/.env
```

### Required Environment Variables

Copy `.env.example` to `.env` and update credentials:

```bash
cp ai-production-os/.env.example ai-production-os/.env
```

Minimum required variables:

```env
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<strong-password>
POSTGRES_DB=ai_os
REDIS_PASSWORD=<strong-password>
API_PORT=8000
GRAFANA_PASSWORD=<strong-password>
```

---

## 2. Development Environment

### 2.1 Start Full Stack

```bash
cd ai-production-os
docker compose up -d
```

This starts: PostgreSQL, Redis, API, Frontend, Worker (3 replicas), Prometheus, Grafana.

The `.override.yml` file is automatically applied in development, adding:
- pgAdmin on port 5050
- Debug mode for API and worker
- Source volume mounts for hot-reloading
- Non-localhost ports for PostgreSQL (5432) and Redis (6379)

### 2.2 Verify Services

```bash
# Check all containers are running
docker compose ps

# Check service health
curl -f http://localhost:8000/health
curl -f http://localhost:9001/health
curl -f http://localhost:3000/

# View logs
docker compose logs -f api
docker compose logs -f worker
docker compose logs -f postgres
```

### 2.3 Start Individual Services

```bash
# API only
docker compose up -d api

# Workers only
docker compose up -d worker

# Database only (for schema work)
docker compose up -d postgres redis
```

### 2.4 Local Development (No Docker)

```bash
# Start API directly
cd api
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Start workers directly
cd workers
pip install -r requirements.txt
python worker.py

# Start frontend
cd v3/frontend
npm install
npm run dev

# Start V1 Flask app (legacy)
cd ..
python app.py --port 5000
```

---

## 3. Staging Environment

### 3.1 Start Production Stack

```bash
cd ai-production-os

# Use production compose file (no override)
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

### 3.2 Verify Services

```bash
# Verify health endpoints
curl -f http://localhost:8000/health
curl -f http://localhost:9001/health
curl -f http://localhost:127.0.0.1:9090/-/healthy

# Check container resource usage
docker stats
```

---

## 4. Production Environment

### 4.1 Pre-Startup Checklist

- [ ] `.env` file has production credentials (not `changeme`)
- [ ] Database backup exists before starting
- [ ] SSL certificates are in place (if using reverse proxy)
- [ ] Firewall rules allow only required ports (8000, 3000)
- [ ]  models are pulled and available
- [ ] Monitoring (Prometheus/Grafana) is configured

### 4.2 Start Production Services

```bash
cd ai-production-os
docker compose -f docker-compose.prod.yml up -d
```

### 4.3 Verify Production Services

```bash
# Verify all services healthy
docker compose -f docker-compose.prod.yml ps

# Check API responds with correct status
curl -s http://localhost:8000/health | python -m json.tool

# Check worker health
curl -s http://localhost:9001/health | python -m json.tool

# Verify queue is processing
curl -s http://localhost:8000/queue | python -m json.tool

# Check metrics endpoint
curl -s http://localhost:9091/metrics
```

---

## 5. Service Health Endpoints

| Service | Health Endpoint | Port |
|---------|----------------|------|
| API (V2) | `GET /health` | 8000 |
| V3 Scheduler | `GET /health` | 8000 |
| Worker Pool | `GET /health` | 9001 |
| Worker Metrics | `GET /metrics` | 9091 |
| PostgreSQL | `pg_isready -U postgres` | 5432 |
| Redis | `redis-cli -a $REDIS_PASSWORD ping` | 6379 |
| Prometheus | `GET /-/healthy` | 9090 |
| Grafana | `GET /api/health` | 3001 |

---

## 6. Shutdown Procedures

### 6.1 Graceful Shutdown

```bash
# Stop all services (containers remain)
docker compose stop

# Stop and remove containers
docker compose down

# Stop and remove containers + volumes (WARNING: destroys data)
docker compose down -v
```

### 6.2 Graceful Worker Shutdown

Workers handle SIGTERM for graceful shutdown:

```bash
# Send SIGTERM to worker container (triggers graceful shutdown)
docker compose kill --signal=SIGTERM worker

# Workers finish current job, then exit within 30 seconds
```

---

## 7. Troubleshooting Startup

### Common Issues

**PostgreSQL won't start:**
```bash
# Check logs
docker compose logs postgres

# Verify volume permissions
docker volume inspect ai-production-os_pgdata

# Reset (WARNING: destroys data)
docker compose down -v
docker compose up -d postgres
```

**Redis password errors:**
```bash
# Verify password matches .env
docker compose exec redis redis-cli -a $REDIS_PASSWORD ping
```

**Worker can't connect to :**
```bash
# Verify  is running
 list

# Check  service status
systemctl status   # Linux
brew services list       # macOS
```

**API won't start (database not ready):**
```bash
# Wait for PostgreSQL health check
docker compose exec postgres pg_isready

# Check API logs for connection errors
docker compose logs api | grep -i "connection"
```
