# Software Factory

Customers describe an app; an AI model writes it; they download a working project.

## Run it

You need Docker.

```bash
./scripts/setup.sh              # creates .env with random keys and shows your setup code
docker compose up -d --build
```

Open http://localhost:3000, create an account and enter the setup code. You are now the
administrator, and everything else is configured on the website under **Admin**:

- **Providers**: AI models, payments, email and sign-in, each with its own credentials. Add several
  AI or email providers and the next one takes over when one fails.
- **Plans**: prices, monthly limits and what the home page shows.
- **Payments**: confirm payments made outside the website, such as bank transfers.
- **Settings**: site name and texts, sign-up, security rules, build options, rate limits.
- **Organizations**: move a customer to another plan.

Builds start working once one AI provider is added. Credentials are encrypted with
`PII_ENCRYPTION_KEY` and never shown again; keep a safe copy of `.env`.

Add `-f docker-compose.yml -f docker-compose.prod.yml` for the hardened settings, and
`--profile monitoring` for Prometheus, Loki and Grafana. Serve the site over HTTPS in
production: browsers don't send its login cookies over plain HTTP, except on localhost.

## Check it

```bash
python3 scripts/smoke_test.py http://localhost:3000    # full path, one real build
python3 -m pytest ../workers/tests                     # needs workers/requirements.txt, pytest
```

These need a running API with an empty database. They attack it as an outsider, configure
it through the admin API, and buy plans, all with simulated providers:

```bash
API_URL=http://localhost:8000 SETUP_CODE=... python3 -m pytest \
    tests/test_access_control.py tests/test_platform_config.py tests/test_payments.py
```

## How it fits together

| Service | Code | Role |
|---|---|---|
| `frontend` | `../v3/frontend` | Website; keeps logins in httpOnly cookies and forwards calls to the API |
| `api` | `main.py`, `api/`, `core/` | Accounts, projects, quotas, admin panel; queues builds (`core/builds.py`) |
| `worker` | `../workers` | Generates, checks and packages apps (`project_builder.py`) |
| `sandbox` | `../workers/sandbox` | Test-runs generated code with no secrets or network, then restarts clean |
| shared | `platform_config/` | Provider types and settings (`catalog.py`), and the clients that use them |
| `migrate` | `migrations/` | Applies new database migrations on each start |

Paid plans follow the payment provider: `core/subscriptions.py` asks it for the real state
when a webhook arrives, while a customer waits on the billing page, and every few minutes.

A build plans the app, writes `schema.sql`, `main.py` (FastAPI) and `static/index.html`,
then checks and test-runs them. Problems go back to the model up to the
number of times set in the admin panel; an app that still fails is not released and doesn't count against the quota.
