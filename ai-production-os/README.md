# Software Factory

Customers describe an app; an AI model writes it; they download a working project.

## Run it

You need Docker, and [Ollama](https://ollama.com) running with a coding model
installed (for example `ollama pull qwen2.5-coder:14b`; larger models give better apps).

```bash
cp .env.example .env    # then set JWT_SECRET_KEY and PII_ENCRYPTION_KEY, and change every "changeme"
docker compose up -d --build
```

Open http://localhost:3000. Set `BUILD_MODEL` in `.env` to choose the model.

Add `-f docker-compose.yml -f docker-compose.prod.yml` for the hardened settings, and
`--profile monitoring` for Prometheus, Loki and Grafana. Serve the site over HTTPS in
production: browsers don't send its login cookies over plain HTTP, except on localhost.

## Check it

```bash
python3 scripts/smoke_test.py http://localhost:3000    # full path, one real build
python3 -m pytest ../workers/tests                     # needs workers/requirements.txt, pytest
```

The access-control tests attack a running API as an outsider:

```bash
API_URL=http://localhost:8000 python3 -m pytest tests/test_access_control.py
```

## Operators

Password reset emails need the `MAIL_*` settings. To make someone a platform admin
(cache tools, system metrics, changing an organization's plan):

```sql
UPDATE users SET role = 'platform_admin' WHERE email = 'you@example.com';
```

## How it fits together

| Service | Code | Role |
|---|---|---|
| `frontend` | `../v3/frontend` | Website; keeps logins in httpOnly cookies and forwards calls to the API |
| `api` | `main.py`, `api/`, `core/` | Accounts, projects, quotas; queues builds (`core/builds.py`) |
| `worker` | `../workers` | Generates, checks and packages apps (`project_builder.py`) |
| `sandbox` | `../workers/sandbox` | Test-runs generated code with no secrets or network, then restarts clean |
| `migrate` | `migrations/` | Applies new database migrations on each start |

A build plans the app, writes `schema.sql`, `main.py` (FastAPI) and `static/index.html`,
then checks and test-runs them. Problems go back to the model up to `MAX_REPAIR_ROUNDS`
times; an app that still fails is not released and doesn't count against the quota.
