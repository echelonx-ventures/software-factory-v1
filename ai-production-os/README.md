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
- **Tax**: tax rates by country and state, issued invoices, and their export for your accountant.
- **Settings**: site name and texts, legal pages, sign-up, security rules, build options, backups, rate limits.
- **Backups**: see the daily backups, or make one now.
- **Organizations**: move a customer to another plan.

Builds start working once one AI provider is added. Credentials are encrypted with
`PII_ENCRYPTION_KEY` and never shown again; keep a safe copy of `.env`.

Add `--profile monitoring` for Prometheus, Loki and Grafana.

New customers confirm their email address with a code before they can build or pay, once an email
provider is set up.

With an email provider, administrators also get an email when a customer orders with a manual payment,
and customers get one for every confirmed payment, saying until when their plan is active. Turn either
off under **Admin > Settings > Payments**.

## Tax and invoices

Turn tax on under **Admin > Settings > Tax and invoices** and set the rates under **Admin > Tax**.
Customers then enter their billing details before paying, and every payment gets a numbered invoice.
In India, enter your GSTIN and use **Fill in 18% GST** for CGST and SGST in your own state and IGST
elsewhere.

Have an accountant check the setup. Not covered: credit notes for refunds, e-invoicing (IRN), amounts
converted to your own currency, looking up tax numbers in official registers, and sending returns.

## Put it on a server

You need a Linux server with Docker, and a domain whose DNS record points to the server. Ports
80 and 443 must be open. Then, in this folder on the server:

```bash
./scripts/setup.sh example.com  # your domain; also turns on the hardened settings
docker compose up -d --build
```

The site is at https://example.com, with a certificate that is fetched and renewed automatically.
Copy `.env` somewhere safe, off the server: backups and saved credentials can't be opened without it.

To back up and then install the latest version:

```bash
./scripts/update.sh
```

## Backups

Every day the `backup` service writes the database and the generated apps to `backups/`, encrypted
with a key derived from `PII_ENCRYPTION_KEY`, and checks that the file can be read back. Add a backup
storage under **Admin > Providers** to keep copies off the server. Administrators get an email when a
backup has a problem.

To restore one, here or on a new server that has the old `.env`:

```bash
./scripts/restore.sh backup-20270101T020000Z.sfb
```

Put a file from the backup storage in `backups/` first. The database from before the restore is kept
under another name. Restore a backup on a test machine now and then to be sure of the steps.

## Check it

The smoke test signs up made-up customers, so turn off email confirmation in Settings while it runs.

```bash
python3 scripts/smoke_test.py http://localhost:3000    # full path, one real build
python3 -m pytest ../workers/tests                     # needs workers/requirements.txt, pytest
```

These need a running API with an empty database. They attack it as an outsider, configure
it through the admin API, and buy plans, all with simulated providers:

```bash
API_URL=http://localhost:8000 SETUP_CODE=... python3 -m pytest \
    tests/test_access_control.py tests/test_platform_config.py tests/test_payments.py tests/test_tax.py \
    tests/test_backup_archive.py
```

## How it fits together

| Service | Code | Role |
|---|---|---|
| `frontend` | `../v3/frontend` | Website; keeps logins in httpOnly cookies and forwards calls to the API |
| `api` | `main.py`, `api/`, `core/` | Accounts, projects, quotas, admin panel; queues builds (`core/builds.py`) |
| `worker` | `../workers` | Generates, checks and packages apps (`project_builder.py`) |
| `sandbox` | `../workers/sandbox` | Test-runs generated code with no secrets or network, then restarts clean |
| `backup` | `backup/` | Daily encrypted backups, copies to S3-compatible storage, restore |
| `caddy` | `deploy/Caddyfile` | HTTPS, on servers set up with a domain |
| shared | `platform_config/` | Provider types and settings (`catalog.py`), and the clients that use them |
| `migrate` | `migrations/` | Applies new database migrations on each start |

Paid plans follow the payment provider: `core/subscriptions.py` asks it for the real state
when a webhook arrives, while a customer waits on the billing page, and every few minutes.
Each payment is marked as announced in the transaction that saves it, and emailed after the commit
(`core/payment_emails.py`): never twice, and not again if the mail server refuses it.

Tax is worked out in `platform_config/tax.py` when a customer subscribes and kept with the
subscription; `core/invoicing.py` issues the invoice in the same transaction that records a payment.

A build plans the app, writes `schema.sql`, `main.py` (FastAPI) and `static/index.html`,
then checks and test-runs them. Problems go back to the model up to the
number of times set in the admin panel; an app that still fails is not released and doesn't count against the quota.
