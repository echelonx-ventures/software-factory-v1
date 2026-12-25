# Codebase Concerns: Security Audit

**Analysis Date:** 2026-04-28

## Executive Summary

This codebase is a multi-version "software factory" platform (V1, V2, V3, MVP, AI Production OS) with severe, systemic security gaps across all layers. Only the `ai-production-os/v2/` variant has any auth implementation, and even that has critical weaknesses. The other 5 application instances run with zero authentication. Every API layer uses wildcard CORS with credentials enabled. No rate limiting, input sanitization, CSRF protection, or database encryption exists anywhere. There are **7 Critical, 12 High, 10 Medium, and 2 Low** severity findings.

---

## 1. AUTHENTICATION / AUTHORIZATION

### [CRITICAL] No authentication on 5 of 6 application instances

**What exists:** Zero authentication middleware on the vast majority of endpoints.
- `/Users/bipin/projects/software-factory-v1/app.py` (Flask) - no auth
- `/Users/bipin/projects/software-factory-v1/api/main.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/ai-production-os/main.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/ai-production-os/backend/main.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/projects.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/queue.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/v3/backend/main.py` (FastAPI) - no auth
- `/Users/bipin/projects/software-factory-v1/workers/worker.py` (standalone) - no auth

**What exists (weak):** Only `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/auth.py` and `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/services/security.py` have JWT auth, and only the `v2/backend/app/routes/projects.py` route enforces it.

**Fix needed:** Every API instance must require authentication. The v2 auth module should be extracted to a shared package and enforced across all routes in all services.

---

### [CRITICAL] Hardcoded JWT secret key

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/auth.py:5`
```python
SECRET_KEY = "CHANGE_THIS_IN_PROD"
```

**Impact:** Anyone who reads the source code (which is trivial since it is in a repo) can forge valid JWT tokens for any user. The key is never loaded from an environment variable.

**Fix needed:** Load from environment variable with no default:
```python
SECRET_KEY = os.environ["JWT_SECRET_KEY"]
```

---

### [MEDIUM] JWT token expiration set to 24 hours

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/auth.py:7`
```python
ACCESS_TOKEN_EXPIRE_HOURS = 24
```

**Impact:** A stolen token remains valid for an entire day. No refresh-token rotation or revocation mechanism exists.

**Fix needed:** Use short-lived access tokens (15 minutes) with separate refresh tokens stored server-side.

---

### [HIGH] Auth schema exists but is not wired into most services

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/auth/schema.sql`

The schema defines `users`, `sessions`, and `org_members` tables, but the main `ai-production-os/api/main.py`, `ai-production-os/api/projects.py`, and `ai-production-os/api/queue.py` routes do not reference auth at all. The `db/schema.sql` file also creates a `projects` table with no `user_id` column, meaning there is no per-user data isolation in the primary service.

**Fix needed:** Add `user_id` to the main `projects` table and enforce row-level security per authenticated user (as done in `v2/backend/app/routes/projects.py`).

---

## 2. CORS - OVERLY PERMISSIVE ON ALL SERVICES

### [CRITICAL] Wildcard origins with credentials enabled

Three of four CORS-configured endpoints pair `allow_origins=["*"]` with `allow_credentials=True`, which is explicitly flagged by OWASP as a critical misconfiguration:

| File | Line | Origin | Credentials |
|------|------|--------|-------------|
| `/Users/bipin/projects/software-factory-v1/ai-production-os/main.py` | 12 | `["*"]` | `True` |
| `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py` | 15 | `["*"]` | `True` |
| `/Users/bipin/projects/software-factory-v1/v3/backend/main.py` | 18 | `["*"]` | `True` |

Even `ai-production-os/backend/main.py:12` uses `allow_origins=["*"]` (credentials=False, but still accepts requests from any origin).

**Impact:** Any malicious website can make authenticated cross-origin requests to these APIs. Combined with the lack of CSRF protection, an attacker can perform any action on behalf of a logged-in user.

**Fix needed:** Replace `allow_origins=["*"]` with an explicit list of trusted origins loaded from environment variables:
```python
allow_origins=os.environ.get("CORS_ORIGINS", "").split(",")
```

---

## 3. SECRETS MANAGEMENT

### [CRITICAL] Hardcoded database passwords in source code

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py:21-26`
```python
DB = {
    "host": "postgres",
    "dbname": "ai_os",
    "user": "postgres",
    "password": "postgres"
}
```
The password is literally `postgres` and the user is the superuser account.

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/api/projects.py:10-15`
```python
DB = {
    "host": os.getenv("DB_HOST", "postgres"),
    "dbname": os.getenv("DB_NAME", "ai_os"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", "postgres"),
}
```
Uses env vars, but falls back to the same hardcoded `postgres` password.

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/db.py:4`
```python
DATABASE_URL = "postgresql://app:app@localhost:5435/ai_factory"
```
Hardcoded connection string with embedded credentials.

---

### [CRITICAL] Hardcoded passwords in docker-compose files

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:9-10`
```yaml
POSTGRES_USER: postgres
POSTGRES_PASSWORD: postgres
```

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/infra/docker-compose.yml:14-16`
```yaml
POSTGRES_USER: app
POSTGRES_PASSWORD: app
```
And line 62: `DATABASE_URL: postgresql://app:app@postgres:5432/ai_factory`
And line 96: `DATABASE_URL: postgresql://app:app@postgres:5432/ai_factory`

---

### [HIGH] `.env` file committed to source

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/.env`
```
DATABASE_URL=postgresql://app:app@postgres:5432/ai_factory
REDIS_HOST=redis
REDIS_PORT=6379
```

This file is inside the source tree and likely tracked in git. It contains database credentials in plaintext.

**Fix needed:** Add `.env` to `.gitignore`. Use Docker secrets or a vault (HashiCorp Vault, AWS Secrets Manager) for production. Use `os.environ.get("DB_PASSWORD")` with no fallback default.

---

### [HIGH] Redis has no authentication configured

All Redis instances (`ai-production-os/docker-compose.yml:23`, `ai-production-os/v2/infra/docker-compose.yml:36`, `ai-production-os/infra/docker/docker-compose.yml:15`) run without a `requirepass` directive and without `--requirepass` in the command. Any container with network access can read/write all keys, including the job queue.

**Fix needed:** Add `command: redis-server --requirepass <strong-password>` and configure `REDIS_PASSWORD` in all dependent services.

---

## 4. INPUT VALIDATION & INJECTION RISKS

### [CRITICAL] Server-Side Template Injection (SSTI)

**File:** `/Users/bipin/projects/software-factory-v1/app.py:153`
```python
return render_template_string(HTML, prompt=prompt, graph=graph, graph_json=graph_json)
```

`render_template_string` compiles and executes the HTML string as a Jinja2 template. The `prompt` variable is user-supplied input from `request.form["prompt"]`. An attacker can inject Jinja2 expressions like `{{ config }}` or `{{ self.__init__.__globals__ }}` to read application config or achieve remote code execution.

**Fix needed:** Use `render_template("index.html")` with a static template file, or switch to `render_template_string` with Jinja2's `SandboxedEnvironment`. Never render user input inside a template string.

---

### [MEDIUM] Potential SQL injection risk patterns

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/backend/main.py:35`
```python
rows=c.execute("select id,name,status,created_at from projects order by created_at desc").fetchall()
```

This particular query has no user input, so it is safe. However, the lack of an ORM or query builder means every new query must be manually audited for string concatenation vulnerabilities. The `create_project` endpoint on line 44 uses parameterized queries correctly.

**Correctly parameterized (safe):** `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py:78-80`
```python
cur.execute(
    "INSERT INTO projects(name,prompt,status,graph) VALUES(%s,%s,%s,%s) RETURNING id",
    (data.name, data.prompt, "queued", json.dumps(graph))
)
```

**Fix needed:** Adopt SQLAlchemy or similar ORM across all services. Never use raw SQL string construction.

---

### [HIGH] User prompt passed directly to subprocess (command injection risk)

**File:** `/Users/bipin/projects/software-factory-v1/workers/worker.py:260-268`
```python
r = subprocess.run(
    ["", "run", model, prompt],
    ...
)
```

The `prompt` is constructed from user-supplied data via `module_prompt()` (line 216-240). While the prompt is passed as an argument (not via `shell=True`), if `model` ever includes user-controllable input, it becomes a command injection vector. Currently `model` comes from `choose_model()` which is internally derived, but the `run_model` function does not validate the `model` parameter.

**Fix needed:** Validate `model` against a whitelist of allowed model names. Add input length limits and character filtering on the prompt before subprocess invocation.

---

### [MEDIUM] No input length validation

None of the Pydantic models enforce maximum string lengths:
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/projects.py:20-28` - `ProjectCreate` has unconstrained `name: str` and `prompt: str`
- `/Users/bipin/projects/software-factory-v1/v3/backend/main.py:164-166` - `AnalyzeReq` has unconstrained `prompt: str`
- `/Users/bipin/projects/software-factory-v1/app.py:163` - `request.get_json(force=True)` - no validation at all

**Impact:** Attackers can submit arbitrarily large payloads, causing memory exhaustion or disk filling.

**Fix needed:** Add `max_length` constraints to all string fields. Add middleware-level request body size limits.

---

### [MEDIUM] No sanitization of file paths in download endpoint

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py:135-150`
```python
folder = f"/generated/{pid}"
```

The `pid` parameter comes directly from the URL path. While FastAPI will reject non-string types, a crafted `pid` like `../../etc/passwd` could potentially escape the intended directory. The `os.path.isdir()` check on line 138 provides some protection but `os.walk` follows symlinks.

**Fix needed:** Validate `pid` is a UUID format. Use `os.path.realpath()` and assert the result starts with `/generated/`.

---

## 5. RATE LIMITING

### [CRITICAL] No rate limiting anywhere

No service implements request rate limiting, throttling, or DoS protection.

- All Flask endpoints in `app.py` are unlimited
- All FastAPI endpoints across all versions have no `slowapi`, `ratelimit`, or custom middleware
- Redis is available (`ai-production-os/api/main.py:28`) but not used for rate limiting
- The worker loop in `workers/worker.py:388` processes jobs in a tight `while True` loop with only 2-second sleep

**Impact:** A single attacker can flood the API, exhausting database connections, disk space (via generated files), and  model inference capacity.

**Fix needed:** Add `slowapi` middleware to all FastAPI services. Add `Flask-Limiter` to the Flask app. Use Redis-backed counters for distributed rate limiting.

---

## 6. DATABASE SECURITY

### [HIGH] PostgreSQL running with default superuser credentials

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:9-10`
```yaml
POSTGRES_USER: postgres
POSTGRES_PASSWORD: postgres
```

The default `postgres` superuser is used. All database connections use this account. There is no least-privilege role for the application.

**Fix needed:** Create an application-specific role with only `SELECT`, `INSERT`, `UPDATE` on the `projects` and `outputs` tables. Use `GRANT`/`REVOKE` to restrict privileges.

---

### [HIGH] Database ports exposed to host network

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:12-13`
```yaml
ports:
  - "5432:5432"
```

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/infra/docker-compose.yml:20-22`
```yaml
ports:
  - "5435:5432"
```

PostgreSQL and Redis ports are bound to `0.0.0.0` on the host, making them reachable from any network interface. Combined with weak passwords, this allows external connections.

**Fix needed:** Remove the `ports` mapping for databases. Use Docker internal networking (services on the same compose network can communicate without port publishing). If external access is needed, bind to `127.0.0.1:5432:5432`.

---

### [HIGH] No TLS/SSL for database connections

All database connections use plain `postgresql://` without SSL:
- `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/db.py:4`
- `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/infra/docker-compose.yml:62`
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py:31` (`psycopg2.connect(**DB)` with no SSL options)

**Fix needed:** Configure `sslmode=require` in connection parameters. Use a CA certificate for production deployments.

---

## 7. DOCKER SECURITY

### [HIGH] Duplicate service name in docker-compose

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:39-49` and `63-73`

The `web` service is defined twice with identical configurations (lines 39-49 and 63-73). This is a YAML duplicate key -- the second definition silently overwrites the first, but the intent is unclear and this indicates a copy-paste error that could mask configuration drift.

---

### [HIGH] Container runs as root with pip install at runtime

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:29`
```yaml
command: sh -c "pip install fastapi uvicorn psycopg2-binary redis pydantic && uvicorn main:app --host 0.0.0.0 --port 8000"
```

Dependencies are installed at container startup (not in a Dockerfile). This means:
- No pinned dependency versions (always installs latest)
- Runs as root (no `USER` directive)
- Uses `python:3.11-slim` base image without hardening

Same pattern in lines 55 and the worker service.

**Fix needed:** Use proper Dockerfiles with `COPY requirements.txt` and `pip install -r requirements.txt` at build time. Add `USER nonroot` directive. Pin all dependency versions.

---

### [MEDIUM] Source code mounted as volumes in containers

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:31`
```yaml
volumes:
  - ./api:/app
```

Source code is bind-mounted from the host. This is appropriate for development but should never be used in production. It also means the container has access to the host filesystem path.

---

### [MEDIUM] No security options in docker-compose

No `security_opt`, `read_only`, `cap_drop`, or `pids_limit` settings on any container. Docker defaults allow all capabilities.

**Fix needed:** Add to all services:
```yaml
security_opt:
  - no-new-privileges:true
read_only: true
cap_drop:
  - ALL
```

---

## 8. ERROR HANDLING & INFORMATION LEAKAGE

### [HIGH] Flask debug mode enabled

**File:** `/Users/bipin/projects/software-factory-v1/app.py:201`
```python
app.run(host="0.0.0.0", port=args.port, debug=True)
```

`debug=True` enables the Werkzeug interactive debugger, which allows arbitrary code execution via the debugger pin. It also exposes full Python tracebacks, source code, and environment variables to the client.

**Fix needed:** Set `debug=False` and use a proper WSGI server (gunicorn) in production.

---

### [HIGH] Internal file paths exposed to API consumers

**File:** `/Users/bipin/projects/software-factory-v1/v3/backend/main.py:308`
```python
return {
    "queued": True,
    "job_id": jid,
    "file": path    # <-- leaks absolute filesystem path
}
```

Returns the absolute path like `/Users/bipin/projects/software-factory-v1/queue/abcd1234.json` to the API caller. This reveals the home directory structure and username.

**Fix needed:** Return only `job_id`. Do not expose filesystem paths.

---

### [MEDIUM] Silent exception swallowing in worker

**File:** `/Users/bipin/projects/software-factory-v1/workers/worker.py:100`
```python
except:
    pass
```

And lines 168-170:
```python
except:
    pass
```

Bare `except:` clauses swallow all exceptions including `KeyboardInterrupt` and `SystemExit`. Failed queue files are silently ignored, making debugging impossible.

---

### [MEDIUM] Job error responses include full exception trace

**File:** `/Users/bipin/projects/software-factory-v1/workers/worker.py:366-367`
```python
job["error"] = str(e)
```

The full exception message is written to the job JSON file. If the exception includes database connection strings or file paths, this becomes a data leak.

---

## 9. DATA PROTECTION

### [HIGH] No per-user data isolation in primary service

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/db/schema.sql`

The `projects` table has no `user_id` column:
```sql
CREATE TABLE IF NOT EXISTS projects (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  prompt TEXT NOT NULL,
  status TEXT DEFAULT 'queued',
  graph JSONB,
  created_at TIMESTAMP DEFAULT now()
);
```

All users see all projects. There is no tenant isolation. In contrast, the v2 service at `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/routes/projects.py:32` correctly filters by `user_id`.

**Fix needed:** Add `user_id UUID REFERENCES users(id) NOT NULL` to the projects table. Filter all queries by authenticated user.

---

### [MEDIUM] No encryption of PII at rest

User data stored in SQLite (`ai-production-os/backend/main.py:6`) and PostgreSQL is unencrypted. The `auth/schema.sql` stores `full_name` and `email` in plaintext. There is no field-level encryption for sensitive data.

**Fix needed:** Enable PostgreSQL `pgcrypto` extension (it is imported in `db/schema.sql:1` but not used for column encryption). Or use application-level encryption for PII fields.

---

### [MEDIUM] Password hashing uses pbkdf2_sha256 only

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/v2/backend/app/core/auth.py:9-12`
```python
pwd = CryptContext(
    schemes=["pbkdf2_sha256"],
    deprecated="auto"
)
```

PBKDF2-SHA256 is acceptable but bcrypt or argon2id provide better resistance to GPU-based cracking attacks.

**Fix needed:** Switch to `schemes=["argon2"]` (requires `argon2-cffi` package).

---

## 10. API SECURITY

### [CRITICAL] No CSRF protection

None of the services implement CSRF tokens or SameSite cookie policies. The Flask app in `app.py` uses form-based POST submissions (`/app.py:123-128`) with no CSRF token validation.

**Fix needed:** Add `Flask-WTF` CSRF protection to the Flask app. For FastAPI services, implement SameSite cookie attributes and custom CSRF header validation.

---

### [CRITICAL] No API key or token authentication

All APIs (V1, V2, V3, MVP, AI Production OS) are completely open. Anyone who can reach the port can:
- Create projects
- Read all project data
- Trigger model inference jobs
- Download generated outputs
- View the queue

There is no API key mechanism, no bearer token requirement on 5 of 6 services, and no OAuth flow.

---

### [MEDIUM] No request signing or integrity checking

API requests have no HMAC signature or `X-Request-Signature` header. Requests can be modified in transit without detection.

---

### [MEDIUM] Host binding on 0.0.0.0

**File:** `/Users/bipin/projects/software-factory-v1/app.py:201`
```python
app.run(host="0.0.0.0", port=args.port, debug=True)
```

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/docker-compose.yml:29`
```yaml
uvicorn main:app --host 0.0.0.0 --port 8000
```

All services bind to `0.0.0.0`, making them accessible from any network interface. In development, this is acceptable. In production, services should be behind a reverse proxy that handles TLS termination.

---

## ADDITIONAL CONCERNS

### [MEDIUM] Health / meta endpoints expose reconnaissance data

All health endpoints return service information that could aid an attacker:
- `/Users/bipin/projects/software-factory-v1/ai-production-os/api/main.py:67-69`: returns `{"status":"running"}`
- `/Users/bipin/projects/software-factory-v1/v3/backend/main.py:217-218`: returns `{"status":"scheduler_running"}`
- `/Users/bipin/projects/software-factory-v1/v3/backend/main.py:222-228`: `/meta` returns all available model names

### [LOW] Schema.sql has org_members without FK to orgs

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/auth/schema.sql:19-25`

The `org_members` table has `org_id UUID NOT NULL` without a foreign key constraint or `orgs` table definition. Orphaned references are possible.

### [LOW] CI/CD pipeline is a no-op

**File:** `/Users/bipin/projects/software-factory-v1/ai-production-os/ci-cd/github-actions.yml:13-19`

All build, test, and deploy steps are `echo` placeholders. No actual security scanning, linting, or testing is performed.

---

## RISK SUMMARY BY SEVERITY

| Severity | Count | Key Areas |
|----------|-------|-----------|
| **Critical** | 7 | Auth missing (5/6 services), SSTI, CORS+credentials, hardcoded JWT secret, no rate limiting, no API auth, no CSRF |
| **High** | 12 | Hardcoded DB passwords, exposed DB ports, no Redis auth, debug mode on, path leakage, no data isolation, no TLS |
| **Medium** | 10 | No input length validation, silent exceptions, no encryption at rest, weak password hashing, volume mounts, missing org FK |
| **Low** | 2 | Orphan schema, no-op CI/CD |

---

## PRIORITIZED REMEDIATION PATH

1. **[P0]** Remove `debug=True` from Flask app (`app.py:201`)
2. **[P0]** Fix SSTI vulnerability in `app.py:153` - use static templates
3. **[P0]** Fix CORS: replace `allow_origins=["*"]` with explicit origin lists on all 4 services
4. **[P0]** Add authentication middleware to all API services (extract from v2)
5. **[P0]** Replace hardcoded `SECRET_KEY` with environment variable
6. **[P0]** Add CSRF protection to Flask form endpoints
7. **[P1]** Move all database credentials to environment variables / Docker secrets
8. **[P1]** Remove database port bindings from docker-compose files
9. **[P1]** Add Redis `requirepass` authentication
10. **[P1]** Add rate limiting (slowapi / Flask-Limiter)
11. **[P2]** Add input length validation on all Pydantic models
12. **[P2]** Add per-user data isolation to primary `projects` table
13. **[P2]** Enable TLS for database connections
14. **[P2]** Switch password hashing to argon2id
15. **[P3]** Harden Docker containers (non-root, read-only, cap-drop)
16. **[P3]** Fix docker-compose duplicate `web` service definition
17. **[P3]** Implement actual CI/CD security scanning

---

*Security audit: 2026-04-28*
