# Deploying AutoReel

AutoReel runs as 17 Compose services in development. For production you can use
a single VPS (simplest), or a PaaS such as Render/Railway with managed Postgres
and Redis. Docker is required; the build machine used to write this repo did not
have it, so the Compose stack has been config-validated but not launched here.

## 1. Prepare configuration

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"        # JWT_SECRET
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"  # AUTOREEL_MASTER_KEY
```

Set `AUTOREEL_ENV=prod`, a strong `SEED_OWNER_PASSWORD`, and `CORS_ORIGINS` to
your dashboard origin. Production settings refuse insecure defaults.

## 2. VPS (Docker Compose)

```bash
docker compose up -d --build
docker compose ps
curl http://localhost:8000/readyz
```

Put nginx (see `infra/nginx/autoreel.conf`) in front, terminate TLS, and expose
only 80/443. Dashboard/API ports can stay bound to localhost.

Build the dashboard with the public URLs your browser will use:

```bash
docker compose build dashboard \
  --build-arg NEXT_PUBLIC_API_URL=https://your-host \
  --build-arg NEXT_PUBLIC_TESTER_API_URL=https://your-host/tester \
  --build-arg NEXT_PUBLIC_ANALYTICS_API_URL=https://your-host/analytics
```

Create the owner: the orchestrator seeds `SEED_OWNER_EMAIL` on first start.
Change the password afterwards (see RUNBOOK).

## 3. Render / Railway / similar

- Managed **PostgreSQL** (pgvector-capable) and **Redis**; set `DATABASE_URL`
  (`postgresql+psycopg://...`) and `REDIS_URL`.
- One service per container, built from the Dockerfiles in this repo **with the
  repository root as build context** (they copy `shared/`).
- Run migrations once: `alembic -c infra/migrations/alembic.ini upgrade head`
  from the orchestrator image, then `python -m app.seed`.
- Exactly **one** `orchestrator-beat` replica. Multiple beats duplicate ticks
  (idempotency prevents double posting, but it wastes budget).
- The Publisher needs a persistent disk for `publisher/profiles` and a
  headless-capable Chromium (`playwright install --with-deps chromium` is in its
  Dockerfile).
- Use **S3-compatible storage** (Cloudflare R2 / AWS S3) for handoffs in any
  multi-host deployment: `STORAGE_BACKEND=s3` plus `S3_*`. A local handoff
  directory only works when every service shares one volume.

## 4. First run checklist

1. Log in at `/login`, change the seeded owner password.
2. `/channels` -- create a channel (or edit the demo one).
3. `/api-keys` -- store provider keys, test them, set primary/fallback routing.
4. Publisher: log in manually once per account (see `publisher/README.md`).
5. Keep **live mode off**: `PUBLISHER_LIVE_MODE=false` forces dry runs. Watch a
   dry run from `/queue`, then enable live mode with `PUBLISHER_DAILY_POST_CAP=1`
   and a long gap on a test account.
6. Configure budgets and alerts in `/settings`.
7. Set up backups (`infra/backups/`) before enabling live publishing.

## 5. Operations

- **Kill switch:** `/settings` (owners) or `PUT /api/v1/settings/kill-switch`.
- **Budgets:** `/settings`; hard stops block scheduler dispatch.
- **Alerts:** Telegram (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) or SMTP
  (`SMTP_URL`, `ALERT_EMAIL`); log-only otherwise. They also appear in `/settings`.
- **Logs:** `/logs` (audit trail) and container logs (JSON).
- **Backups/restore:** `infra/backups/README.md`.
- **Incidents:** `RUNBOOK.md`.

## 6. Security checklist before going live

- [ ] HTTPS everywhere, only 80/443 exposed.
- [ ] Unique `JWT_SECRET` and `AUTOREEL_MASTER_KEY`, stored in a secret manager.
- [ ] `SEED_OWNER_PASSWORD` changed / owner password rotated.
- [ ] `REQUIRE_SERVICE_AUTH=true` for agent APIs (Compose sets it).
- [ ] Test account first; live mode only with low caps.
- [ ] Backups copied off-host and a restore drill completed.
- [ ] Budget hard stops and Telegram alerts verified.
- [ ] Legal review of your channel's topics and platform policies.
