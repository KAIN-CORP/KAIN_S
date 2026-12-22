# Orchestrator

FastAPI API + Celery worker/beat for AutoReel. Owns the job state machine,
authentication, audit trail and (from P6) scheduling, budgets, alerts and the
kill switch.

## Run (inside Docker Compose)

`docker compose up orchestrator orchestrator-worker orchestrator-beat`

The API container applies Alembic migrations and seeds the owner, a demo
channel and a demo job chain before starting Uvicorn.

## Run locally

```bash
pip install -r requirements.txt -r ../requirements-dev.txt
alembic -c ../infra/migrations/alembic.ini upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8000
```

## API

| Method | Path                        | Role      | Purpose                              |
| ------ | --------------------------- | --------- | ------------------------------------ |
| GET    | `/healthz`                  | public    | liveness                             |
| GET    | `/readyz`                   | public    | database readiness                   |
| POST   | `/api/v1/auth/login`        | public    | email/password -> JWT                |
| GET    | `/api/v1/auth/me`           | any       | current user                         |
| POST   | `/api/v1/auth/users`        | owner     | create owner/reviewer                |
| POST   | `/api/v1/auth/change-password` | any    | rotate your own password             |
| POST   | `/api/v1/auth/users/{id}/password` | owner | reset another user's password     |
| GET    | `/api/v1/jobs`              | any       | list jobs (filter status/channel)    |
| POST   | `/api/v1/jobs`              | owner     | create job (idempotent)              |
| GET    | `/api/v1/jobs/stats`        | any       | pipeline counts for the dashboard    |
| GET    | `/api/v1/jobs/{id}`         | any       | job detail                           |
| POST   | `/api/v1/jobs/{id}/transition` | owner   | validated state transition + audit   |
| GET    | `/api/v1/secrets`           | owner     | key metadata only (never the key)     |
| PUT    | `/api/v1/secrets/{provider}/{agent}` | owner | store/rotate an encrypted key |
| DELETE | `/api/v1/secrets/{provider}/{agent}` | owner | remove a key               |
| POST   | `/api/v1/secrets/{provider}/{agent}/validate?capability=llm` | owner | live key check |
| GET    | `/api/v1/providers`         | owner     | adapter catalog by capability        |
| GET    | `/api/v1/providers/configs` | owner     | primary/fallback routing             |
| PUT    | `/api/v1/providers/configs/{agent}/{capability}` | owner | upsert routing   |
| GET    | `/api/v1/costs`             | any       | totals per agent + recent entries    |
| GET    | `/api/v1/jobs/{id}/audit`    | any       | full audit trail for a job           |
| GET/PUT| `/api/v1/settings/kill-switch` | any/owner | read or engage the global stop  |
| GET/PUT| `/api/v1/budgets`           | owner     | list/upsert daily budget limits      |
| GET    | `/api/v1/budgets/status`     | any       | spend today vs the applicable cap    |
| DELETE | `/api/v1/budgets/{scope}/{id}` | owner   | remove a limit                       |
| GET    | `/api/v1/alerts`            | any       | deduplicated alert feed              |
| POST   | `/api/v1/alerts/{id}/acknowledge` | any  | acknowledge an alert                 |
| GET/POST/PATCH | `/api/v1/channels[...]` | any/owner | list/create/update or pause a channel |
| GET/POST/PATCH/DELETE | `/api/v1/accounts[...]` | any/owner | connected platform accounts and login state |
| GET/PATCH | `/api/v1/ideas[...]` | any/owner | scored ideas, accept/reject |
| POST   | `/api/v1/ideas/{id}/job`     | owner     | force-make a brief (unverified -> review) |
| GET/POST/DELETE | `/api/v1/instructions[...]` | any/owner | daily Gatherer instructions |
| GET    | `/api/v1/library`           | any       | produced videos                     |
| GET    | `/api/v1/logs`              | any       | global audit trail                  |

## Scheduler and control plane

Celery Beat runs the pipeline advance (1 min), stuck-job sweep (5 min), budget
check (15 min), Gatherer tick (6 h), Publisher tick (5 min) and Analytics tick
(hourly). The scheduler transitions `BRIEFED -> CREATING`, `CREATED -> TESTING`,
`APPROVED -> SCHEDULED` and due `SCHEDULED -> PUBLISHING`, dispatching to each
agent's queue only when the kill switch is released, the channel is active and
the budget allows it.

Interactive docs: http://localhost:8000/docs

## Roles

- `owner` -- full control (create users, create jobs, transition jobs).
- `reviewer` -- read access; review-queue actions arrive with P4.

## State machine

Transitions live in `shared/state_machine.py`. The API never assigns a status
directly: `POST /jobs/{id}/transition` validates the edge, enforces the
two-retry Creator budget and writes an `audit_log` row. Repeating the same
target state is an idempotent no-op.

## Workers

`app/celery_app.py` configures JSON serialization, UTC and a heartbeat beat
schedule. P6 adds per-agent queues, retries with exponential backoff, budgets
and a dead-letter queue.
