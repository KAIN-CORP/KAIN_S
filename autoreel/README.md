# AutoReel

AutoReel is an automated AI "YouTuber company": five cooperating services
(**Gatherer, Creator, Tester, Publisher, Analytics**) coordinated by an
**Orchestrator**, with a **Master Dashboard**. Agents never call each other
directly -- they exchange validated JSON handoffs and a shared PostgreSQL state
machine, and the Orchestrator decides what runs next.

> **Reference implementation complete (P1-P10).** The full Compose stack, all
> five agents, orchestrator control plane and dashboard are implemented and
> tested (343 tests). Real publishing and real media generation need your API
> keys, platform accounts and a test run; see *Known limitations*.

## Architecture

```
        +--------------------- ORCHESTRATOR (state machine) ---------------------+
        |                                                                        |
 GATHERER ---> CREATOR ---> TESTER ---> PUBLISHER (browser) ---> ANALYTICS ------+
 (research)   (video)     (QA+legal)   (posts like a human)    (feeds Gatherer)
        ^                    |                                        |
        |                    +--> fail: back to Creator (max 2) -> human queue
        +---------------------------- learning loop -------------------+
```

Every job follows a validated state machine
(`shared/state_machine.py`); every transition is timestamped and written to the
audit log. Idempotency keys prevent double-processing and double-posting.

## What is implemented

| Service | Highlights | Tests |
| --- | --- | --- |
| **Gatherer** | RSS/news, Hacker News, Wikipedia, Reddit, Trends interface, YouTube research provider; weighted scoring, cosine dedupe, 2-domain verification, brief generation, daily quota, daily-instruction steering, learning-loop input | 59 |
| **Creator** | Script -> voice -> visuals -> captions -> assembly -> thumbnail/metadata -> handoff; short 9:16 and long 16:9 with chapters; mock/real providers; rejection remediation | 26 |
| **Tester** | All eight checks (technical, factual, copyright, legal, policy, AI disclosure, metadata, originality); strict decision engine; review queue; rejected/ready handoffs | 39 |
| **Publisher** | Playwright persistent profiles, vision action loop, YouTube Studio + Instagram Reels flows, domain allowlist, loop/timeout limits, CAPTCHA/2FA stop, login-status gate, daily caps, dry-run/live mode, no double posting | 47 |
| **Analytics** | 1h/24h/7d snapshots, per-channel insights learning loop, weekly JSON/Markdown reports, optional delivery | 34 |
| **Orchestrator** | JWT auth + roles + password rotation, state machine API, scheduler, provider routing, secrets vault, costs, budgets, alerts, kill switch, stuck-job sweeper, accounts, ideas/force-make, daily instructions, audit log | 65 |
| **Shared** | Contracts, DB models, provider adapters/factory, AES-GCM vault, storage, auth, logging, fallback | 73 |
| **Dashboard** | Login, overview, channels, accounts, ideas, instructions, queue + audit, review, library, analytics, costs, API keys, logs, settings | builds clean |

**343 tests total.** Root `pytest` runs shared + orchestrator (138); each agent
runs its suite from its own folder. `scripts/test-all.ps1` (or `.sh`) runs
everything plus the dashboard build, and CI does the same per service.

## Repository layout

```
autoreel/
  docker-compose.yml  .env.example  DECISIONS.md  DEPLOY.md  RUNBOOK.md
  shared/            # contracts: state machine, schemas, DB models, providers, storage
  orchestrator/      # FastAPI API, Celery worker/beat, scheduler, budgets, alerts, kill switch
  gatherer/          # research agent
  creator/           # video agent
  tester/            # QA + compliance gate
  publisher/         # Playwright browser agent
  analytics/         # performance collector + learning loop
  dashboard/         # Next.js master dashboard
  infra/             # Alembic migrations, nginx, backups
  tests/             # cross-service integration notes/fixtures
```

## Quickstart (Docker Compose)

Requirements: Docker Desktop (or Docker Engine + Compose v2).

```bash
cp .env.example .env       # PowerShell: Copy-Item .env.example .env
# edit JWT_SECRET, AUTOREEL_MASTER_KEY and SEED_OWNER_PASSWORD
docker compose up --build
```

The orchestrator container applies Alembic migrations and seeds the owner, a
demo channel and a demo job on first start.

| Service | URL | Service | URL |
| --- | --- | --- | --- |
| Dashboard | http://localhost:3000 | Tester API | http://localhost:8001 |
| Orchestrator API | http://localhost:8000 | Gatherer API | http://localhost:8002 |
| Publisher API | http://localhost:8003 | Analytics API | http://localhost:8004 |
| Creator API | http://localhost:8005 | MinIO console | http://localhost:9001 |

API docs: `<service-url>/docs`. Sign in to the dashboard with
`SEED_OWNER_EMAIL` / `SEED_OWNER_PASSWORD`.

## First run

1. **Login** at `/login`.
2. **Channels** -- create or edit a channel (niche, tone, quota, schedule).
3. **Instructions** -- optionally set today's steering note for the Gatherer
   (e.g. "2 shorts on mysteries + 1 long on space").
4. **API keys** -- store provider keys (AES-GCM encrypted), test them, set the
   primary/fallback provider per agent capability.
5. **Accounts** -- register YouTube/Instagram profile references, then log in
   manually once inside each Publisher browser profile (`publisher/README.md`).
   The login status gates publishing.
6. **Ideas** -- accept/reject scored topics, or force-make one (always routed to
   human review).
7. **Dry run** -- keep `PUBLISHER_LIVE_MODE=false` (the default) and watch a job
   move through `/queue`. Dry runs stop before the final Publish/Share click.
8. **Budgets & alerts** -- configure them in `/settings` before enabling spend.
9. **Live mode** -- only after a successful dry run, on a test account, with
   `PUBLISHER_DAILY_POST_CAP=1` and a long gap.

## Safety defaults

- Kill switch and per-channel pause; daily budget hard stops; deduplicated alerts.
- Publisher live mode is **off** by default (everything is a dry run), one post
  per account per day, 120-minute minimum gap.
- CAPTCHA, 2FA, login prompts or "unusual activity" stop the job and alert a
  human -- AutoReel never bypasses them.
- Sensitive topics always go to human review. Every Tester report says
  "Automated risk check, not legal advice."
- Agent APIs require the dashboard's JWT when `REQUIRE_SERVICE_AUTH=true`
  (Compose sets it).

> Automated browser posting can violate YouTube/Instagram terms and put
> accounts at risk. Use a test account first. You are responsible for licensed
> media, accurate AI-disclosure flags and platform policies.

## Local development

```bash
python -m venv .venv
. .venv/Scripts/activate           # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r orchestrator/requirements.txt -r requirements-dev.txt
pytest
```

PostgreSQL/Redis are only needed to run services; tests use SQLite in-memory,
mock providers and local handoff storage.

## Testing

```bash
pytest                                   # shared + orchestrator
cd creator   && python -m pytest -q       # repeat for tester, gatherer,
                                         # publisher, analytics
cd dashboard && npm run build             # type-check + production build
```

`npm audit` is clean. Migrations are validated by upgrading/downgrading SQLite
and rendering offline PostgreSQL DDL.

## Deployment

See `DEPLOY.md` (VPS Compose or Render/Railway), `infra/nginx/autoreel.conf`,
`infra/backups/` and `RUNBOOK.md`.

## Known limitations

- **Docker was not available** on the machine where this was built; Compose is
  config-validated but has not been launched here. Run it once end-to-end.
- Video-generation vendor adapters (Runway/Luma/Kling) are intentionally not
  implemented: their APIs are volatile and no credentials/spec were available.
  Mock video keeps the pipeline testable; adding an adapter is one class.
- Platform browser selectors (YouTube Studio, Instagram) are best-effort and
  need maintenance as those UIs change.
- pgvector ANN is not used yet: topic dedupe is exact cosine over a bounded
  recent window in the Gatherer. The pgvector image is ready for a future index.
- YouTube/Instagram analytics sources and some research sources are adapter
  shells until OAuth credentials are configured.
- Legal/defamation and policy checks are automated risk signals, not legal
  advice or a guarantee of platform acceptance.

## Documentation

- `DECISIONS.md` -- architecture decisions and trade-offs
- `DEPLOY.md` -- production deployment
- `RUNBOOK.md` -- operations and incident procedures
- per-service `README.md` files
