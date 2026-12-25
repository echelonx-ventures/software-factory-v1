# Runbook: Dependency Updates

> **Purpose:** Safe procedures for updating Python, Node.js, and system dependencies.
>
> **Last Updated:** 2026-04-28

---

## 1. Dependency Inventory

### 1.1 Python Dependencies

| File | Purpose |
|------|---------|
| `ai-production-os/requirements.txt` | Core API and worker dependencies |
| `api/requirements.txt` | V2 API dependencies |
| `workers/requirements.txt` | Worker dependencies |
| `v3/backend/requirements.txt` | V3 scheduler dependencies |

### 1.2 Node.js Dependencies

| File | Purpose |
|------|---------|
| `v3/frontend/package.json` | Frontend dependencies |
| `frontend/package.json` | Production frontend dependencies |

### 1.3 Docker Images

| Service | Current Image | Update Frequency |
|---------|--------------|-----------------|
| PostgreSQL | postgres:16 | Minor versions monthly |
| Redis | redis:7-alpine | Minor versions monthly |
| API | python:3.11-slim | Patch versions quarterly |
| Frontend | node:20-alpine | LTS versions yearly |
| Worker | python:3.11-slim | Patch versions quarterly |
| Prometheus | prom/prometheus:latest | As needed |
| Grafana | grafana/grafana:latest | As needed |
| pgAdmin | dpage/pgadmin4:latest | As needed |

---

## 2. Update Procedure

### 2.1 Pre-Update Checklist

- [ ] Backup database
- [ ] Create git branch for update
- [ ] Note current versions in changelog
- [ ] Notify team of planned update
- [ ] Schedule during low-traffic window

### 2.2 Python Dependencies

```bash
# 1. Create update branch
git checkout -b deps/update-python-2026-04

# 2. Check for available updates
pip list --outdated

# 3. Update specific package
pip install --upgrade fastapi==0.116.0

# 4. Pin new version in requirements.txt
sed -i 's/fastapi==0.115.0/fastapi==0.116.0/' ai-production-os/requirements.txt

# 5. Test with dry-run install
pip install -r ai-production-os/requirements.txt --dry-run

# 6. Install in test environment
pip install -r ai-production-os/requirements.txt

# 7. Run tests
pytest --tb=short -q

# 8. Run linter
ruff check .

# 9. Run security audit
pip-audit
```

### 2.3 Node.js Dependencies

```bash
# 1. Check for outdated packages
cd v3/frontend
npm outdated

# 2. Update specific package
npm install next@latest

# 3. Update all minor/patch versions
npm update

# 4. Audit for vulnerabilities
npm audit

# 5. Fix auto-fixable vulnerabilities
npm audit fix

# 6. Test build
npm run build

# 7. Run tests
npm test
```

### 2.4 Docker Image Updates

```bash
# 1. Check for new image versions
docker pull postgres:16
docker pull redis:7-alpine

# 2. Update docker-compose.yml with new image tag
# postgres:16 -> postgres:16.x (latest minor)

# 3. Rebuild containers
docker compose build --no-cache

# 4. Start with new images
docker compose up -d

# 5. Verify services
docker compose ps
curl -s http://localhost:8000/health

# 6. Run integration tests
# (deploy to staging first)
```

---

## 3. Breaking Change Detection

### 3.1 Python Breaking Changes

```bash
# Check changelogs for major version bumps
# Key packages to watch:

# FastAPI: check release notes at https://fastapi.tiangolo.com/release-notes/
# SQLAlchemy: check https://docs.sqlalchemy.org/en/20/changelog/
# Pydantic: check https://docs.pydantic.dev/latest/changelog/
# Redis: check https://redis-py.readthedocs.io/
```

Common breaking changes:

| Package | Major Change | Impact |
|---------|-------------|--------|
| FastAPI 0.115 -> 0.116 | Deprecated `@app.on_event` | Replace with `lifespan` |
| SQLAlchemy 1.4 -> 2.0 | Old query syntax deprecated | Update to `select()` syntax |
| Pydantic v1 -> v2 | `dict()` renamed to `model_dump()` | Update all model serialization |
| Redis-py 4 -> 5 | Connection string parsing changed | Verify REDIS_URL format |

### 3.2 Docker Breaking Changes

| Image | Major Change | Impact |
|-------|-------------|--------|
| PostgreSQL 15 -> 16 | pg_hba.conf format changes | Verify authentication config |
| Redis 6 -> 7 | ACL changes | Verify password auth |
| Node 18 -> 20 | ESM default | Verify import syntax |
| Python 3.10 -> 3.11 | Removed deprecated stdlib | Update imports |

---

## 4. Rollback Procedure

### 4.1 Python Rollback

```bash
# Revert requirements.txt
git checkout HEAD~1 -- ai-production-os/requirements.txt

# Reinstall previous versions
pip install -r ai-production-os/requirements.txt

# Restart services
docker compose restart api worker
```

### 4.2 Docker Rollback

```bash
# Revert docker-compose.yml
git checkout HEAD~1 -- ai-production-os/docker-compose.yml

# Rebuild with old images
docker compose build

# Restart
docker compose up -d
```

### 4.3 Full Rollback

```bash
# Rollback entire deployment
git reset --hard <previous-commit>
docker compose build
docker compose up -d
```

---

## 5. Update Schedule

| Component | Frequency | Responsible |
|-----------|-----------|-------------|
| Python dependencies | Monthly | Dev team |
| Node.js dependencies | Monthly | Frontend team |
| Docker images (PostgreSQL, Redis) | Quarterly | DevOps |
| Docker images (Prometheus, Grafana) | Quarterly | DevOps |
| Base images (Python, Node) | Every 6 months | DevOps |
| Security patches | Immediately | All |

### 5.1 Automated Security Scanning

```bash
# Run in CI (already in .github/workflows/ci.yml)
pip-audit
npm audit

# Schedule weekly security scan
0 0 * * 0 cd /path/to/project && pip-audit && npm audit --prefix v3/frontend
```

---

## 6. Version Compatibility Matrix

### 6.1 Current Versions

| Component | Version | Compatibility |
|-----------|---------|--------------|
| Python | 3.11 | FastAPI 0.115, SQLAlchemy 2.0, Redis-py 5 |
| PostgreSQL | 16 | asyncpg 0.30, psycopg2 2.9 |
| Redis | 7 | redis-py 5.0 |
| Node.js | 20 | Next.js (any recent) |

### 6.2 Upgrade Path

```
PostgreSQL 16 -> 16.x (minor only)
Redis 7 -> 7.x (minor only)
Python 3.11 -> 3.12 (test first, planned Q2 2026)
Node 20 -> 22 (LTS, planned Q4 2026)
```
