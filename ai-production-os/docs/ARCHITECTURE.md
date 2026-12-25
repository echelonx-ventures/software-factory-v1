# Architecture Overview

> **Software Factory V1** -- AI-Powered Software Production Pipeline
>
> **Last Updated:** 2026-04-28
> **Version:** 1.0

---

## 1. System Architecture

### 1.1 High-Level Architecture Diagram

```
                                    +---------------------+
                                    |    User Interface    |
                                    |  (Next.js Frontend   |
                                    |   Port 3000)         |
                                    +----------+-----------+
                                               |
                                               | HTTPS
                                               v
                          +----------------------------------------+
                          |           API Gateway (FastAPI)        |
                          |  - Authentication (JWT)                |
                          |  - Rate Limiting (slowapi)             |
                          |  - CORS, Tracing, Logging              |
                          |  - Billing Middleware                  |
                          |  - HTTP Cache                          |
                          |  Port 8000                             |
                          +----------+-----------------------------+
                                     |              |
                           +---------+--+      +----+---------+
                           |              |           |
                           v              v           v
              +----------------+  +--------------+  +----------------+
              |   PostgreSQL   |  |     Redis    |  |   Prometheus   |
              |   Port 5432    |  |   Port 6379  |  |   Port 9090    |
              |                |  |              |  |                |
              | - users        |  | - job queue  |  |   Metrics      |
              | - orgs         |  | - DLQ        |  |   Collection   |
              | - projects     |  | - status     |  |                |
              | - tasks        |  | - cache      |  +--------+-------+
              | - artifacts    |  | - running    |           |
              | - billing      |  | - health     |           v
              +----------------+  +--------------+  +----------------+
                                  +----------------+  |    Grafana     |
                                  |    Host   |  |   Port 3001   |
                                  |                 |  |               |
                                  | - phi4          |  |  Dashboards   |
                                  | - codestral     |  |  Alerts       |
                                  | - qwen3-coder   |  |               |
                                  | - deepseek-coder|  +---------------+
                                  | - llama3:8b     |
                                  | - gemma4        |
                                  +-----------------+
                                         |
                                         v
                           +-----------------------------+
                           |      Worker Pool (x3)        |
                           |  - Redis queue polling       |
                           |  - Model execution           |
                           |  - Retry / fallback          |
                           |  - Health: 9001              |
                           |  - Metrics: 9091             |
                           +------------------------------+
```

### 1.2 Component Summary

| Component | Technology | Port(s) | Purpose |
|-----------|-----------|---------|---------|
| Frontend | Next.js / Node 20 | 3000 | User-facing web application |
| API Server | FastAPI / Python 3.11 | 8000 | REST API, authentication, routing |
| PostgreSQL | PostgreSQL 16 | 5432 | Persistent storage (projects, users, tasks) |
| Redis | Redis 7 Alpine | 6379 | Job queue, cache, health tracking |
| Workers | Python 3.11 (thread pool) | 9001 (health), 9091 (metrics) | LLM model execution, job processing |
| Prometheus | prom/prometheus | 9090 | Metrics collection and storage |
| Grafana | grafana/grafana | 3001 | Dashboards, alerting, visualization |
| pgAdmin | dpage/pgadmin4 | 5050 | Database administration (dev only) |

---

## 2. Component Interactions

### 2.1 Request Flow

```
User -> [Frontend] -> [API Gateway] -> [PostgreSQL] <- Responses
                              |
                              +-> [Redis Queue] -> [Workers] -> [] -> Output
                              |                                        |
                              +-> [Prometheus] (metrics collection)     |
                                                                       v
                                                                [PostgreSQL artifacts]
```

### 2.2 Job Execution Lifecycle

```
POST /schedule         +---------+
    |                  |  Queue   |
    v                  | (Redis)  |
[API writes job] --->  +----+-----+
                            |
                            | BRPOP (blocking)
                            v
                      +----------+
                      |  Worker  |
                      |  Thread  |
                      +----+-----+
                           |
                +----------+----------+
                |                     |
                v                     v
         [Model Execution]    [Cache Check]
         ( run)         (Redis hash)
                |                     |
                v                     v
         [Write Output] <------------+
         (outputs/{job_id}/)
                |
                v
         [Update Status]
         (Redis status hash)
                |
                v
         [API: GET /queue] -> User sees results
```

### 2.3 Model Routing

```
Job Module          ->  Recommended Model      ->  Fallback
-----------------------------------------------------------------
planner             ->  phi4                   ->  llama3:8b
database            ->  deepseek-coder:6.7b    ->  llama3:8b
backend             ->  codestral              ->  llama3:8b
frontend            ->  qwen3-coder-next       ->  llama3:8b
mobile_ui           ->  qwen3-coder-next       ->  llama3:8b
copywriting         ->  gemma4                 ->  llama3:8b
seo                 ->  gemma4                 ->  llama3:8b
payments            ->  codestral              ->  llama3:8b
notifications       ->  codestral              ->  llama3:8b
workflow_engine     ->  codestral              ->  llama3:8b
qa                  ->  llama3:8b              ->  llama3:8b
deploy              ->  phi4                   ->  llama3:8b
```

---

## 3. Data Flow

### 3.1 Prompt-to-Build Pipeline

```
1. Prompt Intake
   User submits natural language prompt via Frontend or API.

2. Type Detection (v3/backend/main.py: detect_type())
   - Analyzes prompt keywords
   - Classifies as: saas, mobile_app, landing_page, automation, default

3. Module Assignment (v3/backend/main.py: MODULE_LIBRARY)
   - Maps project type to module list
   - Assigns models per module (MODEL_RECOMMEND)

4. Job Scheduling (v3/backend/main.py: POST /schedule)
   - Generates job_id (UUID)
   - Writes JSON payload to queue/{job_id}.json
   - Logs event to logs/events.log

5. Graph Building (app.py: build_graph()) -- V1 alternative
   - Detects modules from keywords
   - Builds DAG with dependencies
   - Saves graph to graph/{graph_id}.json

6. Worker Execution (workers/worker.py)
   - Polls queue directory every 2 seconds
   - Reads queued jobs
   - Routes to appropriate model
   - Executes via  subprocess
   - Writes outputs to outputs/{job_id}/

7. Quality Assurance (quality/score.py)
   - Validates output against standards/rules.json
   - Scores from 10 (deductions for missing/invalid content)
   - Produces QA reports in reports/qa/

8. Release Packaging
   - Aggregates outputs into release package
   - Generates release docs in reports/release/
```

### 3.2 Database Schema Relationships

```
organizations (1) ----< (N) projects
                           |
                           +----< (N) project_modules
                           |         |
                           +----< (N) tasks <---+
                           |                    |
                           +----< (N) artifacts  | (via module_id)
                           |                    |
                           +----< (N) agent_runs|
                           |                    |
                           +----< (N) qa_reports|
                           |                    |
                           +----< (N) release_packages
                           |
users (1) ----< (N) org_members >---- (N) organizations
```

**Key relationships:**
- An organization owns many projects.
- A project has many modules (execution steps).
- A module generates many tasks (individual LLM calls).
- Tasks produce artifacts (generated code, docs) and agent runs (LLM telemetry).
- QA reports and release packages are project-level summaries.
- Users belong to organizations via org_members with a role.

---

## 4. Security Architecture

### 4.1 Authentication & Authorization

```
+----------+     +----------+     +-------------+     +--------------+
|   User   | --> |   JWT    | --> |   Auth      | --> |  RBAC Check  |
|  Login   |     |  Token   |     |  Middleware |     | (org_members)|
+----------+     +----------+     +-------------+     +--------------+
     |                |                 |                   |
     v                v                 v                   v
[POST /auth/login] [HS256/RS256] [get_current_user] [org_id filter]
     |                |                 |                   |
     v                v                 v                   v
[passlib/           [exp claim]    [Deny if       [Deny if user
 argon2]                                expired]       not in org]
```

### 4.2 Network Security

```
                    INTERNET
                       |
                  +----+----+
                  |   Nginx   |  (TLS termination -- planned)
                  |  Ingress  |
                  +----+----+
                       |
            +----------+----------+
            |                     |
      +-----+-----+         +-----+-----+
      |  default   |         |   internal  |  (no external access)
      |  network   |         |   network    |
      +-----+-----+         +-----+-----+
            |                     |
     +------+------+      +------+------+
     |             |      |             |
   [API]        [Frontend] [PostgreSQL] [Redis]
```

- The `internal` network (defined in `docker-compose.yml` with `internal: true`) has **no external connectivity**.
- PostgreSQL and Redis are bound to `127.0.0.1` on the host (not exposed to the network).
- All containers run with `read_only: true` and `no-new-privileges:true`.
- API endpoints use `@limiter.limit()` for rate limiting.
- Passwords are hashed with Argon2/bcrypt via Passlib.

### 4.3 Container Security

| Setting | Value | Purpose |
|---------|-------|---------|
| `read_only` | `true` | Prevents filesystem modifications |
| `security_opt` | `no-new-privileges:true` | Prevents privilege escalation |
| `tmpfs` | `/tmp` | Writable temp directory for API/worker |
| `user` | `appuser` (non-root) | Workers and API run as non-root |
| `restart` | `unless-stopped` | Auto-restart on failure |

---

## 5. Deployment Architecture

### 5.1 Docker Compose Stack (Development/Staging)

```bash
# Production stack (from ai-production-os/docker-compose.yml)
docker compose -f ai-production-os/docker-compose.yml up -d

# Development stack (applies docker-compose.override.yml on top)
docker compose -f ai-production-os/docker-compose.yml \
               -f ai-production-os/docker-compose.override.yml up -d
```

**Service dependencies:**
```
postgres (healthy) ─┬─> api (healthy) ─> frontend
redis (healthy) ────┘
postgres (healthy) ─┬─> worker
redis (healthy) ────┘
api ──────────────────> prometheus ─> grafana
```

### 5.2 Production Deployment Targets

| Environment | Deployment Method | Scaling |
|------------|-------------------|---------|
| Development | Docker Compose (override) | Single node |
| Staging | Docker Compose (prod) | Single node |
| Production (small) | Docker Compose | 3 worker replicas |
| Production (medium) | Kubernetes | HPA for workers |
| Production (enterprise) | Kubernetes + on-prem | Multi-node cluster |

### 5.3 CI/CD Pipeline

```
Push to main/PR ──> [CI Pipeline]
                        |
                   +----+----+
                   |         |
              [ruff lint]  [pytest]
                   |         |
                   +----+----+
                        |
                   [pip-audit]
                        |
                   [Docker Build]
                        |
                   [Compose Config Validate]
```

Defined in `.github/workflows/ci.yml`.

---

## 6. Multi-Tenant Architecture

```
+---------------------------------------------------+
|                   Platform                        |
|                                                   |
|  +-------------+  +-------------+  +------------+ |
|  |  Org A      |  |  Org B      |  |  Org C     | |
|  |             |  |             |  |            | |
|  |  Users      |  |  Users      |  |  Users     | |
|  |  Projects   |  |  Projects   |  |  Projects  | |
|  |  Quotas     |  |  Quotas     |  |  Quotas    | |
|  |  Billing    |  |  Billing    |  |  Billing   | |
|  +-------------+  +-------------+  +------------+ |
|                                                   |
|  +----------------------------------------------+ |
|  |            Shared Infrastructure             | |
|  |  PostgreSQL | Redis | Workers |        | |
|  +----------------------------------------------+ |
+---------------------------------------------------+
```

**Isolation mechanisms:**
- **Row-level**: All `projects`, `tasks`, `artifacts` tables have `org_id` foreign keys. Queries filter by `org_id`.
- **Quota-level**: Each tier (Starter, Growth, Pro, Enterprise) has build and token quotas from `billing/pricing.json`.
- **Billing-level**: `billing_events` tracks per-organization usage.
- **Future**: Row-level security (PostgreSQL RLS) can enforce org_id at the database level.

---

## 7. Event-Driven Architecture

### 7.1 Job Queue Events

```
Job Lifecycle:

  queued --> dequeued --> running --> done
                    |                 |
                    |                 +--> partial (some modules failed)
                    |
                    +--> running (retry 1) --> running (retry 2) --> DLQ
```

### 7.2 Metrics Events

```
Worker emits Prometheus metrics:
  - worker_pool_configured (gauge): Total configured workers
  - worker_pool_active (gauge): Currently active workers
  - llm_cache_hits (counter): Cache hit count
  - llm_cache_misses (counter): Cache miss count
  - llm_cache_hit_rate (gauge): Hit rate percentage
  - worker_dlq_depth (gauge): Dead-letter queue size
  - worker_queue_depth (gauge): Queue waiting size
```

### 7.3 Logging Events

All components use structured logging (`structlog`):
- Workers emit: `job_start`, `module_start`, `module_complete`, `module_failed`, `job_complete`, `job_failed`
- API emits: `root_accessed`, `outputs_accessed`, `job_scheduled`
- DLQ emits: `job_moved_to_dlq` with `job_id`, `error`, `retry_count`

---

## 8. Scaling Strategy

### 8.1 Current Scaling

| Resource | Current | How to Scale |
|----------|---------|-------------|
| API replicas | 1 | Increase `--workers` in Gunicorn command (Dockerfile) |
| Workers | 3 threads | Set `WORKER_COUNT` environment variable |
| PostgreSQL | 1 instance | Read replicas (future), connection pool tuning |
| Redis | 1 instance | Redis Cluster (future), maxmemory configuration |

### 8.2 Future Scaling (Kubernetes)

| Resource | K8s Mechanism | Metric |
|----------|--------------|--------|
| Workers | HPA | Redis queue depth |
| API | HPA | CPU utilization / request latency |
| PostgreSQL | StatefulSet + read replicas | Connection count |
| Redis | Redis Cluster / Sentinel | Memory usage |

### 8.3 Bottleneck Analysis

1. **LLM inference time** (MODEL_TIMEOUT=240s per call) is the primary bottleneck. Parallel module execution is limited by GPU availability.
2. **Queue depth** grows when worker throughput < job arrival rate. Scale by increasing `WORKER_COUNT` or adding worker nodes.
3. **GPU memory contention** occurs when multiple models run concurrently. Partition GPUs or serialize model execution.
4. **Database connection pool** exhaustion under high API concurrency. Tune SQLAlchemy `pool_size` and `max_overflow`.

---

## 9. Execution Graph (DAG)

### 9.1 V2 Execution Graph

```
         planning
            |
     +------+------+
     |      |      |
 frontend backend database
     |      |      |
     +------+------+
            |
     +------+------+------+
     |      |            |
   QA      Security   Performance
     |      |            |
     +------+------+------+
            |
      release_docs
            |
     release_ready
```

Defined in `config/execution_graph_v2.json` with 11 nodes, dependency resolution, and global rules:
- Max parallel nodes: 3
- Retry limit: 2
- Parent success required
- Block release on failures

### 9.2 Dynamic Graph (V1)

The V1 system (`app.py`) builds graphs dynamically from prompt keywords:

```python
KEYWORDS = {
    "frontend": ["frontend", "ui", "react", "next.js", "website", "landing"],
    "backend": ["backend", "api", "server", "service", "webhook"],
    "database": ["database", "db", "postgres", "schema", "sql"],
    "qa": ["qa", "test", "testing", "bug"],
    "security": ["security", "auth", "fraud", "abuse"],
    "release": ["deploy", "release", "launch", "production"],
    "planning": ["build", "platform", "app", "software", "system"]
}
```

Every graph includes a `planning` node as the root. All other nodes depend on planning.

---

## 10. Quality System

### 10.1 Scoring Engine

`quality/score.py` validates output against `standards/rules.json`:

- Starts at score 10
- -2 for each missing "must_include" pattern
- -3 for each present "must_not_include" pattern
- -2 for content under 200 characters
- Floor at 0

### 10.2 Quality Standards

| Role | Must Include | Must Not Include |
|------|-------------|------------------|
| backend | FastAPI, @app, BaseModel | leads = [], in-memory, TODO, placeholder |
| frontend | export default, className, return ( | lorem ipsum, TODO |
| copy | CTA | generic |

---

## 11. Observability Stack

| Layer | Tool | Endpoint | Purpose |
|-------|------|----------|---------|
| Metrics | Prometheus | :9090 | Time-series metric collection |
| Dashboards | Grafana | :3001 | Visualization, alerting |
| Errors | Sentry | SDK | Error tracking |
| Logs | structlog | JSON | Structured application logging |
| Tracing | OpenTelemetry | Middleware | Request tracing |
| Alerts | Slack/Email/PagerDuty | Webhook | Incident notification |

Middleware stack in API (`api/main.py`):
```
TraceMiddleware -> LoggingMiddleware -> PrometheusMiddleware -> Route Handler
```

---

## 12. Project Type Support

The system supports these project types, each with a different module library:

| Type | Modules |
|------|---------|
| saas | planner, database, backend, frontend, payments, notifications, qa, deploy |
| mobile_app | planner, backend, database, mobile_ui, qa, deploy |
| landing_page | planner, frontend, copywriting, seo, qa, deploy |
| automation | planner, workflow_engine, backend, notifications, qa |
| default | planner, backend, frontend, qa |

**Capabilities:** frontend, backend, database, authentication, payments, notifications, dashboard, admin_panel, analytics, workflow_engine, api_integration, seo, copywriting, testing, deployment, mobile_ui, desktop_ui, cli_interface, browser_manifest, file_processing

---

*A complete architecture reference for Software Factory V1.*
