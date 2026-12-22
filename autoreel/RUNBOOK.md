# Runbook

Operational procedures for AutoReel. Later phases append CAPTCHA, login-expiry
and budget incidents.

## First start

```bash
cp .env.example .env
# edit JWT_SECRET and SEED_OWNER_PASSWORD, then:
docker compose up --build
```

The API container runs migrations and seeds the owner, a demo channel and a
demo job. Sign in at http://localhost:3000 with `SEED_OWNER_EMAIL` /
`SEED_OWNER_PASSWORD`.

## Dashboard cannot reach the API

1. Check `NEXT_PUBLIC_API_URL` in `dashboard/.env.local` (local) or the compose
   environment. It must be reachable **from your browser**, not from the
   dashboard container.
2. `curl http://localhost:8000/healthz` and `/readyz`.
3. CORS errors? Add the dashboard origin to `CORS_ORIGINS` (comma-separated).

## API returns 503 on /readyz

PostgreSQL is unreachable. `docker compose ps`, then
`docker compose logs postgres`. The API stays up (liveness) but is not ready.

## Migrations

```bash
alembic -c infra/migrations/alembic.ini upgrade head
alembic -c infra/migrations/alembic.ini current
alembic -c infra/migrations/alembic.ini downgrade -1   # careful in production
```

Never edit an applied migration; create a new revision.

## Password rotation / locked out

- Signed in: `POST /api/v1/auth/change-password` with
  `{"current_password": "...", "new_password": "..."}`.
- Owner resetting a reviewer/owner: `POST /api/v1/auth/users/{user_id}/password`
  with `{"new_password": "..."}` (owner only).
- Existing JWTs remain valid until they expire (default 60 min). Rotate
  `JWT_SECRET` if you need to invalidate every session immediately.

Last-resort bootstrap if the only owner is locked out and no other owner exists:

```bash
docker compose exec orchestrator python - <<'PY'
from sqlalchemy import select
from app.db import SessionLocal
from shared.auth import hash_password
from shared.db.models import User
with SessionLocal() as db:
    user = db.scalar(select(User).where(User.email == "owner@autoreel.local"))
    user.password_hash = hash_password("new-strong-password")
    db.commit()
PY
```

## Rotate the JWT secret

Change `JWT_SECRET` and restart the orchestrator and workers. Every existing
session becomes invalid; users sign in again.

## Worker/beat not processing

```bash
docker compose logs orchestrator-worker
docker compose exec redis redis-cli ping
docker compose exec orchestrator celery -A app.celery_app.celery inspect ping
```

The heartbeat task runs every 60 s.

## Lost a job / stuck job

Jobs move only through the state machine. Inspect `GET /api/v1/jobs/{id}` and
`audit_log` rows for the job, then use
`POST /api/v1/jobs/{id}/transition` with the correct target. Never edit
`jobs.status` directly.

## Emergency stop

P1: stop the publisher/orchestrator containers. The global kill switch and
per-channel pause arrive in P6 (`/settings`).

## Platform account warning (CAPTCHA, 2FA, unusual activity)

Publisher jobs stop, screenshot, alert and stay in `PUBLISHING` -- never try to
bypass. Sign in manually in the persistent profile, complete the challenge,
verify on the platform whether anything was posted, then resolve the job
manually. If a post succeeded, record it; if not, move the job back through a
valid transition and retry.

## Agent services and ports

| Service | Port | Service | Port |
| --- | --- | --- | --- |
| Dashboard | 3000 | Publisher API | 8003 |
| Orchestrator | 8000 | Analytics API | 8004 |
| Tester API | 8001 | Creator API | 8005 |
| Gatherer API | 8002 | Postgres / Redis / MinIO | 5432 / 6379 / 9000 |

## Publisher live mode

`PUBLISHER_LIVE_MODE=false` is the default: API/queued runs are forced to dry
runs and the periodic tick dispatches nothing. Before enabling it:

1. Complete a dry run for the same manifest (check `/queue` and the response).
2. Use a test account with a valid persistent profile.
3. Keep `PUBLISHER_DAILY_POST_CAP=1` and `PUBLISHER_MIN_GAP_MINUTES>=120`.
4. Set `PUBLISHER_LIVE_MODE=true`, restart `publisher-api` and
   `publisher-worker`, and watch the first publish.
5. Turn it back off immediately on any anomaly or platform warning.

## Connected accounts / login status

`/accounts` registers a platform, a profile reference and a channel. The
cookies live only in `publisher/profiles/<account>/` (persistent volume; never
commit it).

- After logging in manually, set the account status to `logged_in` in
  `/accounts` (the Publisher also does this after a successful publish).
- `expired`, `logged_out` or `captcha` blocks publishing before a browser opens
  and raises an alert. Log in manually, then set it back to `logged_in`.
- Removing an account row does not delete the browser profile on disk.

## Service authentication

Compose sets `REQUIRE_SERVICE_AUTH=true`: agent APIs (Tester, Gatherer,
Creator, Publisher, Analytics) require the same bearer JWT as the orchestrator.
The dashboard sends it automatically. For curl:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"owner@autoreel.local","password":"..."}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -H "Authorization: Bearer $TOKEN" http://localhost:8001/api/v1/review
```

`/healthz`, `/docs` and `/openapi.json` stay public per service.

## Budget alerts

Alerts appear in `/settings` and (when configured) Telegram/email. At the warn
ratio, review spend in `/costs`; at 100% a hard stop blocks scheduler dispatch.
Fix by raising the limit, pausing a channel, or waiting for the UTC day to roll
over. Do not disable the hard stop just to unblock a job.

## Stuck jobs / dead-letter handling

The Orchestrator sweeper flags jobs that stopped moving, raises a `job.stuck`
alert and adds them to review. The job row (with its payload) is the dead-letter
record.

1. Read `/queue` -> select the job -> audit trail.
2. Check handoff artifacts (`failed/<job_id>`, `ready/<job_id>`) and screenshots.
3. If the job is in `PUBLISHING`, check the platform first -- it may have posted.
   Never "retry" it blindly; the publisher's idempotency guard is the last line
   of defence.
4. Resume only through `POST /api/v1/jobs/{id}/transition` with a valid target.
   Never edit `jobs.status` in SQL.

## Provider failures

Provider outages raise `ProviderUnavailableError`/`ProviderRateLimitError`.
Configure a fallback in `/api-keys`; `provider.fallback` appears in the JSON logs
when it is used. Validate keys from the same page. Real video-generation vendors
need a custom adapter (`shared/providers/adapters.py`) before they appear in the
catalog.

## Backups and restore

```bash
./infra/backups/backup.sh
./infra/backups/restore.sh backups/autoreel-<stamp>.dump backups/handoff-<stamp>.tar.gz
```

Keep `PUBLISHER_LIVE_MODE=false` after a restore until a human checks jobs in
`PUBLISHING` and the audit trail. See `infra/backups/README.md`.

## Chaos recovery checklist

| Scenario | Expected behaviour | Operator action |
| --- | --- | --- |
| Worker killed mid-job | job stays in its state; sweeper alerts + review item | inspect, then retry through a transition |
| Login expired | publisher stops + alerts | log in manually, resolve |
| Provider down | fallback provider used if configured | check `/costs` and logs |
| Broker down | dispatch recorded on job (`last_error`), sweeper alerts | restart Redis/worker |
| Duplicate tick | idempotency + publish-log checks skip | none |
| Budget reached | dispatch blocked, alert raised | adjust budget or wait |

## Live-mode incident: suspected double post

Do not delete PublishLog rows. Compare platform timestamps with
`publish_logs`/`published/<job_id>/publish_log.json`, take screenshots, and
record findings in the job's review item. Then fix the cause before re-enabling
live mode.
