# Software Factory V1 - Complete Project Documentation

> **Last Updated:** 2026-04-28
> **Project Root:** `/Users/bipin/projects/software-factory-v1`

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Architecture](#2-architecture)
3. [Execution Graph](#3-execution-graph)
4. [AI Model Routing](#4-ai-model-routing)
5. [Core Components](#5-core-components)
   - 5.1 [Entry Points](#51-entry-points)
   - 5.2 [API Layer](#52-api-layer)
   - 5.3 [Workers](#53-workers)
   - 5.4 [Scripts](#54-scripts)
6. [Configuration](#6-configuration)
7. [Database Schema](#7-database-schema)
8. [Directory Structure](#8-directory-structure)
9. [Business Strategy](#9-business-strategy)
10. [Sales & GTM](#10-sales--go-to-market)
11. [Pricing & Monetization](#11-pricing--monetization)
12. [Templates](#12-templates)
13. [Templates & Catalog](#12-templates)
14. [Agent Registry](#13-agent-registry)
15. [Quality System](#14-quality-system)
16. [Observability Stack](#15-observability-stack)
17. [Enterprise Features](#16-enterprise-features)
18. [Marketplace Vision](#17-marketplace-vision)
19. [Deployment](#18-deployment)
20. [Project Roadmap](#19-project-roadmap)
21. [Key Principles](#20-key-principles)
22. [File Index](#22-file-index)

---

## 1. Project Overview

Software Factory V1 is an **AI-powered software production pipeline** that transforms natural language prompts into complete, deployable software projects. It uses a multi-agent architecture with specialized LLM models for each stage of the software development lifecycle.

**Core Flow:** Prompt Intake -> Execution Graph -> Queue -> AI Agents -> Build Outputs -> QA/Security -> Release Package

**Tagline:** One prompt -> deployable company-grade software.

---

## 2. Architecture

### High-Level Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Next.js |
| Backend API | FastAPI / Flask |
| Database | PostgreSQL |
| Queue | Redis |
| Workers | Python () |
| AI Models |  (phi4, codestral, qwen3, etc.) |
| Orchestration | Docker Compose |
| Execution Graph | Directed Acyclic Graph (DAG) |

### System Components

```
                    +-----------------+
                    |   User Prompt   |
                    +--------+--------+
                             |
                             v
              +----------------------------+
              |    Graph Builder (app.py)  |
              |  Detect modules, build DAG  |
              +----------------+-----------+
                               |
                               v
                    +-----------------+
                    |  Queue System   |
                    |  (JSON files +  |
                    |    Redis)       |
                    +--------+--------+
                             |
                             v
              +----------------------------+
              |     Worker Engine          |
              |  - Singleton lock          |
              |  - Priority scheduling     |
              |  - Model routing           |
              |  - Retry/fallback          |
              +----------------+-----------+
                               |
            +------------------+------------------+
            |                  |                  |
            v                  v                  v
      +-----------+      +-----------+      +-----------+
      | Planner   |      | Backend   |      | Frontend  |
      | Agent     |      | Agent     |      | Agent     |
      +-----------+      +-----------+      +-----------+
            |                  |                  |
            +------------------+------------------+
                               |
                               v
                    +-----------------+
                    |    QA/Security   |
                    |    + Release     |
                    +--------+--------+
                             |
                             v
                    +-----------------+
                    |   Outputs &     |
                    |   Reports       |
                    +-----------------+
```

---

## 3. Execution Graph

### V1 Graph (app.py)

Dynamic graph generated from prompt keyword detection.

**Detection Keywords:**
- `frontend` -> "frontend", "ui", "react", "next.js", "website", "landing"
- `backend` -> "backend", "api", "server", "service", "webhook"
- `database` -> "database", "db", "postgres", "schema", "sql"
- `qa` -> "qa", "test", "testing", "bug"
- `security` -> "security", "auth", "fraud", "abuse"
- `release` -> "deploy", "release", "launch", "production"
- `planning` -> "build", "platform", "app", "software", "system"

**Subtasks per Module:**
- Planning: requirements, architecture, roadmap
- Frontend: design_system, pages, forms, seo
- Backend: routes, business_logic, validation
- Database: schema_design, indexes, migrations
- QA: unit_tests, integration_tests, regression_tests
- Security: auth_audit, rate_limits, secrets_scan
- Release: build_check, deploy_plan, rollback_plan

### V2 Execution Graph (config/execution_graph_v2.json)

Full DAG with dependencies and parallel execution support.

```
  planning
      |
   +--+--+
   |  |  |
frontend backend database
   |  |  |
   +--+--+
     |
   +---+---+
   |   |   |
  QA  Sec  Perf
   |   |   |
   +---+---+
     |
  release_docs
     |
 release_ready
```

**Global Rules:**
- Max parallel nodes: 3
- Retry limit: 2
- Parent success required
- Block release on failures

---

## 4. AI Model Routing

### Model Assignment Matrix

| Module | Model | Purpose |
|--------|-------|---------|
| Planning | phi4 | Requirements, architecture, strategy |
| Frontend | qwen3-coder-next | UI/UX, Next.js components |
| Backend | codestral | APIs, services, business logic |
| Database | deepseek-coder:6.7b | Schema design, migrations |
| QA | llama3:8b | Tests, audits, regression |
| Security | phi4 | Auth audit, secrets scan |
| Release | llama3:8b | Build check, deploy plan |
| Copywriting | gemma4 | Text/content generation |

### Worker Model Routing (v3/backend/main.py)

**Module Library by Project Type:**

| Type | Modules |
|------|---------|
| saas | planner, database, backend, frontend, payments, notifications, qa, deploy |
| mobile_app | planner, backend, database, mobile_ui, qa, deploy |
| landing_page | planner, frontend, copywriting, seo, qa, deploy |
| automation | planner, workflow_engine, backend, notifications, qa |
| default | planner, backend, frontend, qa |

**Available Models:** phi4, qwen3-coder-next, codestral, deepseek-coder:6.7b, gemma4, llama3:8b, Auto Route

---

## 5. Core Components

### 5.1 Entry Points

| File | Description |
|------|-------------|
| `app.py` | Flask web app (V1). Prompt intake, graph builder, queue. Runs on :5000. CLI mode via `--cli` flag. |
| `ai-production-os/main.py` | FastAPI main (V2). Routes projects and queue. Orchestrator entry point. |
| `ai-production-os/backend/main.py` | FastAPI backend (V2). SQLite-backed project CRUD. Runs on :8000. |
| `v3/backend/main.py` | FastAPI scheduler (V3). Analyze prompts, schedule jobs, queue management. |
| `ai-production-os/scripts/run.sh` | Bootstrap script. Creates SQLite DB, prints startup commands. |

### 5.2 API Layer

| File | Description |
|------|-------------|
| `api/main.py` | V2 production API. FastAPI with PostgreSQL + Redis. Project CRUD, graph building, download zip. Runs on :8000. |
| `ai-production-os/api/main.py` | Root API module. Imports projects and queue routers. |
| `ai-production-os/api/projects.py` | Project endpoints (create, list, get). |
| `ai-production-os/api/queue.py` | Queue endpoints (list, status). |

### 5.3 Workers

| File | Description |
|------|-------------|
| `workers/worker.py` | Core worker (V3). Singleton lock, priority queue, model routing,  execution. Polls queue dir every 2s. |
| `workers/execution_graph_runner.py` | Executes the V2 DAG graph with dependency resolution. |
| `workers/dynamic_graph_synthesizer.py` | Synthesizes dynamic execution graphs from prompts. |
| `ai-production-os/real-worker/_worker.py` |  worker for local execution. Reads from local_queue.json, writes outputs. |

### 5.4 Scripts

| File | Description |
|------|-------------|
| `scripts/factory_run.sh` | Parallel build script. Runs 5  models concurrently (frontend, backend, db, copy, qa). |
| `scripts/orchestrate_build.sh` | Orchestration wrapper for multi-module builds. |
| `scripts/router.py` | Model router. Selects best model for a given role from config/models.json. |
| `scripts/run_task.sh` | Task runner for individual modules. |
| `scripts/status.sh` | Build status checker. |
| `scripts/run_workflow.py` | Workflow execution engine. |
| `daemon/worker_loop.sh` | Worker loop daemon. |
| `daemon/health.sh` | Health check daemon. |
| `daemon/archive.sh` | Output archiving daemon. |

---

## 6. Configuration

| File | Description |
|------|-------------|
| `config/execution_graph_v2.json` | Full V2 DAG definition with 11 nodes, dependencies, outputs, global rules. |
| `config/models.json` | Model registry: Auto Route, phi4, codestral, gemma4, qwen3-coder-next, llama3:8b, deepseek-coder:6.7b. |
| `config/roles.json` | Role definitions: planning, frontend, backend, copy, analysis, qa, devops, marketing. |
| `config/capabilities.json` | Project types (10) and capabilities (16). |
| `config/intents.json` | Intent types: software_project, image_generation, writing, research, automation, data_task, general_request. |
| `config/intent_taxonomy.json` | Intent classification taxonomy. |
| `config/workflows.json` | Workflow definitions (e.g., consultos_launch). |
| `config/orchestrator.json` | Orchestrator config: components, default models, max_parallel=3. |
| `config/settings.json` | User settings: workspace path, recent paths. |

---

## 7. Database Schema

### V2 Production Schema (ai-production-os/database/schema.sql)

**Core Tables:**

| Table | Purpose | Key Columns |
|-------|---------|-------------|
| users | User accounts | id, email, password_hash, role, status |
| organizations | Multi-tenant orgs | id, owner_id, name, slug, plan, status |
| projects | Build projects | id, org_id, name, prompt, status, graph (JSONB) |
| project_modules | Module breakdown | id, project_id, seq, module_key, model_name, depends_on |
| tasks | Individual tasks | id, project_id, module_id, title, status, input/output payloads |
| agent_runs | Agent execution logs | id, project_id, task_id, model_name, tokens, cost, runtime_ms |
| artifacts | Generated outputs | id, project_id, task_id, artifact_type, file_path, checksum |
| qa_reports | QA results | id, project_id, severity_score, passed, summary, details |
| release_packages | Release artifacts | id, project_id, version_tag, status, zip_path, deploy_target |
| billing_events | Revenue tracking | id, org_id, event_type, amount, currency |

**Indexes:**
- idx_projects_status
- idx_tasks_project, idx_tasks_status
- idx_agent_runs_project
- idx_artifacts_project

### Auth Schema (ai-production-os/auth/schema.sql)

| Table | Purpose |
|-------|---------|
| users | User authentication |
| sessions | Session/token management |
| org_members | Organization membership/RBAC |

### CRM Schema (ai-production-os/crm/schema.sql)

| Table | Purpose |
|-------|---------|
| leads | Sales lead tracking |
| deals | Deal pipeline management |

### V1 SQLite Schema (ai-production-os/scripts/run.sh inline)

Simplified table: projects(id, name, prompt, status, output, created_at)

---

## 8. Directory Structure

```
software-factory-v1/
|-- app.py                          # Flask entry point (V1)
|-- agents/                         # Agent definitions
|-- ai-production-os/               # V2 Production OS (main subsystem)
|   |-- README.md                   # Quick start guide
|   |-- main.py                     # FastAPI orchestrator
|   |-- docker-compose.yml          # Full stack (pg, redis, api, web, worker)
|   |-- docker-compose.override.yml # Dev overrides
|   |-- api/                        # API modules
|   |   |-- main.py
|   |   |-- projects.py
|   |   |-- queue.py
|   |-- agents/                     # Agent registry
|   |   |-- registry.json
|   |-- analytics/                  # KPIs and SQL
|   |   |-- kpis.md
|   |   |-- revenue_metrics.sql
|   |-- auth/                       # Auth schema
|   |   |-- schema.sql
|   |-- backend/                    # Backend API
|   |   |-- main.py
|   |-- billing/                    # Pricing
|   |   |-- pricing.json
|   |-- contracts/                  # Service agreements
|   |   |-- simple_service_agreement.md
|   |-- crm/                        # CRM schema
|   |   |-- schema.sql
|   |-- dashboard/                  # CEO reports
|   |   |-- ceo_report.py
|   |-- database/                   # DB schema
|   |   |-- schema.sql
|   |   |-- init.sql
|   |-- db/                         # Alternative DB schema
|   |   |-- schema.sql
|   |-- docs/                       # Strategy docs
|   |   |-- FIRST_REVENUE.md
|   |   |-- UNICORN_PATH.md
|   |   |-- REALITY_CHECK.md
|   |   |-- NEXT_90_DAYS.md
|   |   |-- AGENT_LOGIC.md
|   |   |-- NO_MORE_THEORY.md
|   |   |-- DB_ARCHITECTURE.md
|   |   |-- HARD_TRUTH.md
|   |   |-- MONEY_FIRST.md
|   |   |-- SCALE_REALITY.md
|   |-- enterprise/                 # Enterprise features
|   |   |-- features.md
|   |-- frontend/                   # Next.js frontend stub
|   |   |-- next.config.js
|   |   |-- package.json
|   |-- generated/                  # Generated outputs
|   |-- infra/                      # Infrastructure
|   |-- marketplace/                # Marketplace vision
|   |   |-- vision.md
|   |-- migrations/                 # DB migrations
|   |   |-- 001_init.sql
|   |-- monetization/               # Offers/pricing
|   |   |-- offers.json
|   |-- mvp-source-tree/            # MVP source tree docs
|   |   |-- README.md
|   |-- observability/              # Monitoring stack
|   |   |-- stack.md
|   |-- orchestrator/               # Execution graph
|   |   |-- execution_graph.py
|   |-- outreach/                   # Sales outreach
|   |-- proposals/                  # Proposal templates
|   |   |-- template.md
|   |-- prompts/                    # Prompt templates
|   |-- production-runner/          # Production runner
|   |-- real-worker/                #  worker
|   |   |-- _worker.py
|   |-- revenue/                    # Revenue tracking
|   |-- scripts/                    # Run scripts
|   |   |-- run.sh
|   |   |-- run-api.sh
|   |   |-- run_local_stack.sh
|   |   |-- run_real_stack.sh
|   |   |-- run_frontend.sh
|   |   |-- run_ceo_report.sh
|   |   |-- daily_revenue_plan.sh
|   |-- seeds/                      # Demo data
|   |   |-- demo_jobs.json
|   |-- services/                   # Service modules
|   |   |-- model_router.py
|   |-- templates/                  # Project templates
|   |   |-- catalog.json
|   |-- v2/                         # V2 docs
|   |   |-- README.md
|   |-- workers/                    # Worker implementations
|-- api/                            # V1 API
|   |-- main.py
|-- apps/                           # Built applications
|-- archive/                        # Archived builds
|-- brain/                          # System identity / config
|-- config/                         # All configuration
|   |-- execution_graph_v2.json
|   |-- models.json
|   |-- roles.json
|   |-- capabilities.json
|   |-- intents.json
|   |-- intent_taxonomy.json
|   |-- workflows.json
|   |-- orchestrator.json
|   |-- settings.json
|-- daemon/                         # Background services
|   |-- worker_loop.sh
|   |-- health.sh
|   |-- archive.sh
|-- db/                             # Database stubs
|-- exports/                        # Exported outputs
|-- graph/                          # Execution graph JSON files
|   |-- 9cac8fbb.json
|   |-- system-identity.json
|-- logs/                           # Event logs
|-- ops/                            # Operations
|   |-- log.py
|-- outputs/                        # Build outputs
|   |-- planning/
|   |   |-- roadmap.md
|   |   |-- backlog.md
|   |-- database/
|   |   |-- schema.sql
|   |-- frontend/
|   |-- backend/
|   |-- [uuid-hex]/                 # Per-job outputs
|       |-- 01_planner.md
|       |-- 02_database.sql
|       |-- 03_backend.md
|       |-- 04_frontend.md
|-- policies/                       # Policy definitions
|-- prompts/                        # Prompt templates
|-- queue/                          # Job queue files
|-- quality/                        # Quality tools
|   |-- score.py
|   |-- clean.py
|-- queue/                          # Queue storage
|-- reports/                        # QA and release reports
|   |-- qa/
|   |   |-- unit_results.json
|   |   |-- integration_results.json
|   |   |-- e2e_results.json
|   |   |-- performance.json
|   |-- security/
|   |   |-- security_audit.md
|   |-- release/
|   |   |-- changelog.md
|   |   |-- checklist.md
|   |   |-- final_status.json
|   |-- [timestamp]_backend.json
|-- runtime/                        # Runtime config
|-- schedules/                      # Scheduled jobs
|-- scripts/                        # Build and run scripts
|   |-- factory_run.sh
|   |-- orchestrate_build.sh
|   |-- router.py
|   |-- run_task.sh
|   |-- status.sh
|   |-- run_workflow.py
|-- standards/                      # Quality standards
|   |-- rules.json
|-- templates/                      # Template definitions
|-- tmp/                            # Temporary files
|-- ui/                             # UI stubs
|-- v3/                             # V3 subsystem
|   |-- frontend/                   # Next.js app (installed)
|   |   |-- README.md
|   |   |-- AGENTS.md
|   |   |-- 
|   |   |-- package.json
|   |   |-- next.config.ts
|   |   |-- tsconfig.json
|   |-- backend/                    # V3 scheduler API
|       |-- main.py
|       |-- start_factory.sh
|-- workers/                        # Worker processes
|   |-- worker.py
|   |-- execution_graph_runner.py
|   |-- dynamic_graph_synthesizer.py
```

---

## 9. Business Strategy

### First Revenue Strategy (docs/FIRST_REVENUE.md)

Sell manually before automation is perfect.

| Offer | Price |
|-------|-------|
| Landing Page | $199 |
| MVP Starter | $499 |
| SaaS Prototype | $999 |
| Full Custom Sprint | $2,500 |

### Unicorn Scale Path (docs/UNICORN_PATH.md)

| Stage | Strategy |
|-------|----------|
| 1 | SaaS subscriptions |
| 2 | Usage-based billing on agent runs |
| 3 | Marketplace take-rate on third-party models |
| 4 | White-label licensing |
| 5 | Enterprise on-prem annual contracts |
| 6 | Autonomous software fund (equity + fees) |

### Next 90 Days (docs/NEXT_90_DAYS.md)

**Days 1-30:** Ship MVP (prompt intake, queue, worker gen, dashboard, billing)
**Days 31-60:** Growth (templates, referrals, SEO, teams, review engine)
**Days 61-90:** Scale (enterprise sales, white label, marketplace, observability, auto-healing)

---

## 10. Sales & Go-To-Market

### GTM Plan (ai-production-os/sales/go_to_market.md)

| Phase | Goal | Target | Channels |
|-------|------|--------|----------|
| 1 | 0 -> $10k MRR | Agencies, indie founders, SaaS builders, IT teams | Twitter/X, LinkedIn, YouTube, Reddit, cold email |
| 2 | $10k -> $100k MRR | Growing base | Affiliate, white-label agencies, partnerships, case studies |
| 3 | $100k+ MRR | Enterprise | Enterprise contracts, dedicated clusters, on-prem |

### First 10 Buyer Targets (ai-production-os/clients/first_10_targets.md)

1. Local doctors (booking systems)
2. Lawyers (lead funnels)
3. Coaches (member portals)
4. Realtors (CRM)
5. Astrology consultants
6. CA / tax firms
7. Tuition centers
8. Small ecommerce brands
9. Agencies (white-label builds)
10. Overloaded freelancers

### Proposal Template (ai-production-os/proposals/template.md)

- Problem/Solution framing
- Scope: Discovery -> Build -> QA -> Launch
- Timeline: 3-14 days
- Payment: 50% upfront, 50% on delivery
- Guarantee: 7-day revision window

---

## 11. Pricing & Monetization

### Service Offers (ai-production-os/monetization/offers.json)

| Service | Price | Delivery |
|---------|-------|----------|
| Landing Page in 24 Hours | $199 | 24h |
| MVP SaaS Build | $999 | 7 days |
| Marketplace Platform | $2,999 | 14 days |
| AI Automation Setup | $1,499 | 5 days |
| Monthly CTO-as-a-Service | $2,499 | monthly |

### SaaS Tiers (ai-production-os/billing/pricing.json)

| Tier | Price |
|------|-------|
| Starter | $199 |
| Growth | $999 |
| Pro | $2,999 |
| Enterprise | $10,000 |

---

## 12. Templates

### Template Catalog (ai-production-os/templates/catalog.json)

| Template | Price |
|----------|-------|
| SaaS CRM | $99 |
| Marketplace App | $149 |
| Astrology Platform | $199 |
| ERP System | $299 |
| EdTech Platform | $249 |

---

## 13. Agent Registry

### Agent Definitions (ai-production-os/agents/registry.json)

| Agent | Model | Purpose | Outputs |
|-------|-------|---------|---------|
| Planner | phi4 | Convert prompt into execution strategy | prd.md, architecture.md, graph.json |
| DB Architect | deepseek-coder:6.7b | Generate schema, migrations, performance design | schema.sql, migrations.sql |
| Backend | codestral | Generate APIs, services, auth, workers | main.py, routes/*, services/* |
| Frontend | qwen3-coder-next | Generate UI/UX and Next.js app | app/*, components/* |
| QA | llama3:8b | Tests, breakpoints, regression checks | tests/*, qa_report.md |
| Security | phi4 | Auth audit, secrets scan, abuse prevention | security_report.md |
| Super Integrator | phi4 | Merge outputs, remove contradictions, upgrade quality | master_review.md, fix_plan.md |
| Release | phi4 | Package, version, deploy plan | release.zip, deploy.md |

---

## 14. Quality System

### Scoring Engine (quality/score.py)

Validates output against role-based rules from `standards/rules.json`.
- Starts at score 10
- -2 for each missing "must_include" pattern
- -3 for each present "must_not_include" pattern
- -2 for content under 200 chars
- Floor at 0

### ANSI Cleaner (quality/clean.py)

Strips ANSI escape codes from output files.

### Standards Rules (standards/rules.json)

| Role | Must Include | Must Not Include |
|------|-------------|------------------|
| backend | FastAPI, @app, BaseModel | leads = [], in-memory, TODO, placeholder |
| frontend | export default, className, return ( | lorem ipsum, TODO |
| copy | CTA | generic |

### QA Reports (reports/qa/)

- `unit_results.json` - Unit test results
- `integration_results.json` - Integration test results
- `e2e_results.json` - End-to-end test results
- `performance.json` - Performance audit results

---

## 15. Observability Stack

### Stack Definition (ai-production-os/observability/stack.md)

| Category | Tool |
|----------|------|
| Metrics | Prometheus |
| Dashboards | Grafana |
| Errors | Sentry |
| Logs | Loki / ELK |
| Tracing | OpenTelemetry |
| Alerts | Slack / Email / PagerDuty |

### KPIs (ai-production-os/analytics/kpis.md)

**Revenue:** MRR, ARR, Gross Margin, CAC, LTV
**Product:** Prompt->Build conversion %, Successful builds %, Avg build time, Avg fixes, Day-30 retention
**Ops:** Queue latency, Worker uptime, Token cost/customer, Error rate
**Sales:** Demo booked, Trial started, Paid conversion

---

## 16. Enterprise Features

### Feature List (ai-production-os/enterprise/features.md)

1. SSO / SAML Login
2. RBAC Permissions
3. Audit Trails
4. Private Model Clusters
5. On-Prem Deployment
6. SLA Support
7. Custom Agents
8. Dedicated Success Manager
9. Security Review Pack

---

## 17. Marketplace Vision

### Future Marketplace (ai-production-os/marketplace/vision.md)

Allow third parties to sell:
- Prompt templates
- Agent packs
- UI kits
- API modules
- Integrations
- Fine-tuned models
- Security packs

**Take Rate:** 20%

---

## 18. Deployment

### Docker Compose Stack (ai-production-os/docker-compose.yml)

| Service | Image | Port | Description |
|---------|-------|------|-------------|
| postgres | postgres:16 | 5432 | PostgreSQL database |
| redis | redis:7 | 6379 | Redis queue |
| api | python:3.11-slim | 8000 | FastAPI backend |
| web | node:20 | 3000 | Next.js frontend |
| worker | python:3.11-slim | - | Background worker |

### Local Start Commands

```bash
# Start full stack
docker compose -f ai-production-os/docker-compose.yml up -d

# Start backend only
cd ai-production-os/backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8001

# Start V1 Flask app
python app.py --port 5000

# Start V3 scheduler
cd v3/backend
python main.py

# Start worker
cd workers
python worker.py

# Start frontend
cd v3/frontend
npm run dev
```

### Service Health Checks

| Endpoint | Service |
|----------|---------|
| http://127.0.0.1:8001/health | V2 Backend |
| http://127.0.0.1:8000/ | V2 API (postgres-backed) |
| http://127.0.0.1:5000/ | V1 Flask |
| http://127.0.0.1:3000/ | Next.js Frontend |

---

## 19. Project Roadmap

### Current Status

| Area | Status |
|------|--------|
| Prompt intake & graph builder | Working (V1 + V2 + V3) |
| Queue system | Working (file-based + Redis) |
| Worker engine | Working (V3 with priority scheduling) |
| Database schema | Designed (PostgreSQL) |
| API layer | Working (FastAPI) |
| Frontend | Next.js scaffolding only |
| QA system | Rule-based scoring |
| Docker orchestration | docker-compose defined |
| Authentication | Schema designed, not implemented |
| CRM | Schema designed, not implemented |
| Billing | Pricing defined, not implemented |
| Enterprise features | Feature list defined |
| Marketplace | Vision defined |

### Project Types Supported

web_app, saas, api_service, automation, landing_page, mobile_app, desktop_app, cli_tool, browser_extension, custom

### Capabilities

frontend, backend, database, authentication, payments, notifications, dashboard, admin_panel, analytics, workflow_engine, api_integration, seo, copywriting, testing, deployment, mobile_ui, desktop_ui, cli_interface, browser_manifest, file_processing

### Intents

software_project, image_generation, writing, research, automation, data_task, general_request

---

## 20. Key Principles

### No More Theory (docs/NO_MORE_THEORY.md)

Three things needed:
1. Run system
2. Submit prompts
3. Sell outputs

### Hard Truth (docs/HARD_TRUTH.md)

1. Stop collecting architecture dopamine
2. Run one working pipeline end-to-end
3. Get one paying user
4. Use revenue to prioritize
5. Ruthlessly cut complexity

### Money First (docs/MONEY_FIRST.md)

1. Send 50 offers
2. Close 1 client
3. Use platform to deliver
4. Collect testimonial
5. Raise price

Without sales, this is a hobby project.

### Scale Reality (docs/SCALE_REALITY.md)

Bottlenecks (in order):
1. Distribution
2. Sales
3. Positioning
4. Delivery discipline
5. Case studies

---

## 21. Key Logic Summary

### Prompt -> Graph Flow (app.py)

1. Receive prompt text
2. `detect_modules()` - match keywords to module names
3. Always prepend "planning" module
4. `build_graph()` - create nodes with seq, model, depends_on, subtasks
5. Save graph to `graph/{graph_id}.json`
6. Optionally `queue_graph()` - save to queue for worker processing

### Worker Execution Flow (workers/worker.py)

1. `ensure_singleton()` - check PID file for existing worker
2. Poll `queue/` directory every 2 seconds
3. `queued_jobs()` - read all .json files with status "queued"
4. `estimate_cost()` - prioritize small jobs first
5. `choose_model()` - map module to model (planner->phi4, else fallback->llama3:8b)
6. `module_prompt()` - generate module-specific prompt
7. `run_model()` - execute via  subprocess with timeout
8. Fallback to llama3:8b on model failure
9. Write outputs to `outputs/{job_id}/{seq}_{module}.{ext}`
10. Log all events to `logs/events.log`

### V3 Scheduler Flow (v3/backend/main.py)

1. `POST /analyze` - detect project type from prompt
2. Map to module library (saas, mobile_app, landing_page, automation, default)
3. Assign models per module
4. `POST /schedule` - create job payload, write to queue dir
5. Worker picks up from queue and executes

---

## 22. File Index

### Root Files

| File | Lines | Type |
|------|-------|------|
| app.py | 202 | Flask entry point |

### Root Directories

| Directory | Contents |
|-----------|----------|
| agents/ | Agent definitions |
| ai-production-os/ | Main V2 production subsystem |
| api/ | V1 API |
| apps/ | Built application outputs |
| archive/ | Archived builds |
| brain/ | System identity |
| config/ | Configuration files (9 files) |
| daemon/ | Background service scripts |
| db/ | Database stubs |
| exports/ | Exported outputs |
| graph/ | Execution graph JSON files |
| logs/ | Event logs |
| ops/ | Operations utilities |
| outputs/ | Build outputs (planning, database, frontend, backend, per-job) |
| policies/ | Policy definitions |
| prompts/ | Prompt templates |
| queue/ | Job queue JSON files |
| quality/ | Quality scoring tools |
| reports/ | QA, security, release reports |
| runtime/ | Runtime configuration |
| schedules/ | Scheduled job definitions |
| scripts/ | Build/run/orchestrate scripts |
| standards/ | Quality standards rules |
| templates/ | Template definitions |
| tmp/ | Temporary files |
| ui/ | UI stubs |
| v3/ | V3 subsystem (frontend, backend) |
| workers/ | Worker processes |

### AI Production OS Files

| File | Type |
|------|------|
| README.md | Quick start |
| main.py | FastAPI orchestrator |
| docker-compose.yml | Container orchestration |
| docker-compose.override.yml | Dev overrides |
| api/main.py | API root |
| api/projects.py | Project endpoints |
| api/queue.py | Queue endpoints |
| agents/registry.json | 8 agents |
| analytics/kpis.md | KPI definitions |
| analytics/revenue_metrics.sql | Revenue SQL |
| auth/schema.sql | Auth tables |
| backend/main.py | SQLite backend |
| billing/pricing.json | SaaS pricing |
| contracts/simple_service_agreement.md | Service agreement |
| crm/schema.sql | CRM tables |
| dashboard/ceo_report.py | CEO metrics |
| database/schema.sql | Full PostgreSQL schema |
| database/init.sql | DB initialization |
| db/schema.sql | Alternative schema |
| docs/FIRST_REVENUE.md | Revenue strategy |
| docs/UNICORN_PATH.md | Scale vision |
| docs/REALITY_CHECK.md | Execution priorities |
| docs/NEXT_90_DAYS.md | 90-day plan |
| docs/AGENT_LOGIC.md | 6-layer agent logic |
| docs/NO_MORE_THEORY.md | Action over planning |
| docs/DB_ARCHITECTURE.md | DB design rationale |
| docs/HARD_TRUTH.md | Execution discipline |
| docs/MONEY_FIRST.md | Sales focus |
| docs/SCALE_REALITY.md | Bottleneck ordering |
| enterprise/features.md | 9 enterprise features |
| frontend/next.config.js | Next.js config |
| frontend/package.json | Frontend dependencies |
| marketplace/vision.md | Marketplace vision |
| migrations/001_init.sql | Initial migration |
| monetization/offers.json | 5 service offers |
| mvp-source-tree/README.md | MVP architecture |
| observability/stack.md | 6 observability tools |
| orchestrator/execution_graph.py | Graph execution |
| proposals/template.md | Proposal template |
| real-worker/_worker.py | Local  worker |
| scripts/run.sh | Bootstrap script |
| scripts/run-api.sh | API runner |
| scripts/run_local_stack.sh | Local stack |
| scripts/run_real_stack.sh | Real stack |
| scripts/run_frontend.sh | Frontend runner |
| scripts/run_ceo_report.sh | Report runner |
| scripts/daily_revenue_plan.sh | Revenue plan |
| seeds/demo_jobs.json | Demo data |
| services/model_router.py | Model routing |
| templates/catalog.json | 5 templates |
| v2/README.md | V2 quick start |

### Config Files

| File | Key Content |
|------|-------------|
| execution_graph_v2.json | 11-node DAG, 6 modules |
| models.json | 7 model options |
| roles.json | 8 roles |
| capabilities.json | 10 types, 16 capabilities |
| intents.json | 7 intent types |
| intent_taxonomy.json | Intent classification |
| workflows.json | Workflow definitions |
| orchestrator.json | Components + models |
| settings.json | User preferences |

### Worker Files

| File | Purpose |
|------|---------|
| workers/worker.py | Core worker (singleton, priority, ) |
| workers/execution_graph_runner.py | DAG execution |
| workers/dynamic_graph_synthesizer.py | Dynamic graph generation |
| ai-production-os/real-worker/_worker.py | Local queue worker |

### Script Files

| File | Purpose |
|------|---------|
| scripts/factory_run.sh | Parallel 5-model build |
| scripts/orchestrate_build.sh | Build orchestration |
| scripts/router.py | Model selection |
| scripts/run_task.sh | Single task runner |
| scripts/status.sh | Status checker |
| scripts/run_workflow.py | Workflow runner |
| daemon/worker_loop.sh | Worker daemon |
| daemon/health.sh | Health check |
| daemon/archive.sh | Archive |

---

## Quick Reference

### Run the System

```bash
# V1 - Flask app
python app.py --port 5000

# V1 - CLI mode
python app.py --cli "Build a SaaS CRM with backend and database"

# V2 - Full stack
cd ai-production-os
docker compose up -d

# V2 - Backend only
cd ai-production-os/backend
uvicorn main:app --reload --port 8001

# V3 - Scheduler
cd v3/backend
python main.py

# Worker
cd workers
python worker.py
```

### API Endpoints

| Endpoint | Method | System | Description |
|----------|--------|--------|-------------|
| `/` | GET | V1 | Web UI |
| `/api/generate` | POST | V1 | Build graph from prompt |
| `/api/queue` | POST | V1 | Build + queue |
| `/` | GET | V2 API | Health check |
| `/projects` | GET | V2 API | List projects |
| `/projects` | POST | V2 API | Create project |
| `/projects/{id}` | GET | V2 API | Get project |
| `/projects/{id}/download` | GET | V2 API | Download zip |
| `/health` | GET | V2 Backend | Health check |
| `/projects` | GET | V2 Backend | List projects (SQLite) |
| `/projects` | POST | V2 Backend | Create project (SQLite) |
| `/auth/signup` | POST | V2 Backend | User signup |
| `/auth/login` | POST | V2 Backend | User login |
| `/` | GET | V3 Scheduler | Health check |
| `/meta` | GET | V3 Scheduler | Available models/types |
| `/analyze` | POST | V3 Scheduler | Analyze prompt |
| `/schedule` | POST | V3 Scheduler | Schedule job |
| `/queue` | GET | V3 Scheduler | List queue |

---

*Generated on 2026-04-28. All file paths relative to project root: `/Users/bipin/projects/software-factory-v1`*
