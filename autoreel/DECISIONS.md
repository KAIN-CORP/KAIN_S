# Architecture Decision Log

Every significant choice made while building AutoReel. Newest decisions are
appended at the bottom.

## D-001 Monorepo with a plain shared package

All services live in one repository. `shared/` is imported through
`PYTHONPATH=/app` (containers) or the pytest `pythonpath` setting (local) instead
of being pip-packaged. This keeps Docker builds simple and avoids publishing an
internal package. Each service still owns its requirements and Dockerfile.

## D-002 Portable SQLAlchemy models, PostgreSQL in production

Models use SQLAlchemy 2.0 typed mappings with portable types (`Uuid`, `JSON`,
`Enum(native_enum=False)`), so the API test suite can run on SQLite in-memory.
Production runs PostgreSQL (pgvector image). The JSON columns use a JSONB
variant on PostgreSQL. pgvector itself is enabled in P5 when topic dedupe lands.

## D-003 UTC everywhere

All timestamps are timezone-aware UTC (`datetime.now(timezone.utc)`), in the
database, the API and the state machine. The dashboard renders local time.

## D-004 Job state machine is the single source of truth

`shared/state_machine.py` owns the allowed transitions; the database only stores
the current state. Every transition goes through `apply_transition()`, which
returns an immutable record (from, to, timestamp, actor, reason, retry count).
The orchestrator persists that record to `audit_log`. Invalid transitions and
retry-limit violations raise typed errors.

Creator retries: the initial attempt plus at most 2 retries. `jobs.retry_count`
counts rejections; `REJECTED → CREATING` is refused once it exceeds 2, forcing
`NEEDS_REVIEW`.

## D-005 Handoff contracts are strict Pydantic v2 models

`brief.json`, `manifest.json` and `test_report.json` are validated with
`extra="forbid"` so producers cannot silently add fields that consumers ignore.
A confirmed claim must carry at least two independent sources. The test report
must include at least one timestamp per check and its overall verdict must match
its individual verdicts. Each report carries the disclaimer "Automated risk
check, not legal advice.".

## D-006 Auth for P1: JWT + PBKDF2, roles owner/reviewer

Access tokens are HS256 JWTs (`sub`, `role`, `exp`, `iat`). Passwords are hashed
with PBKDF2-HMAC-SHA256 (600k iterations, per-user salt) from the standard
library, avoiding a native bcrypt dependency on Windows. The `secrets` table
already stores AES-GCM-encrypted provider keys; the vault management API and key
rotation workflow arrive in P2.

The dashboard keeps the token in `localStorage` for P1. Moving it to an
httpOnly cookie (with CSRF protection) is required before production and is
tracked for P10.

## D-007 Dashboard shell: minimal shadcn-style components

Rather than running the shadcn CLI, the dashboard vendors the small primitives
it needs (`button`, `card`, `input`, `badge`) in the same style, with Tailwind.
Live updates use polling in P1; SSE/WebSocket streaming is added with the queue
page in P6.

## D-008 Docker not available in the build environment

Docker is not installed on the development machine where P1 was built, so
`docker-compose.yml` is delivered and reviewed but was not executed. Backend
tests run against SQLite in-memory; the Alembic migration is validated by
rendering offline PostgreSQL DDL. Running `docker compose up --build` is the
first task on a machine with Docker.

## D-009 Secrets never enter logs or the frontend

Structured JSON logging (`shared/logging.py`) only logs explicitly passed
fields. API responses for secrets will return metadata (provider, owner agent,
rotated_at), never the decrypted value. AES-GCM ciphertext and nonces are stored
as separate `bytea` columns.

## D-010 One queue per concern, Celery defaults now

P1 configures a single Celery app with JSON serialization, UTC and a heartbeat
beat schedule. Per-agent queues, retry/backoff policies and dead-letter handling
are added in P6 together with budgets and the kill switch.

## D-011 Next.js upgraded from 14 to 16.5.1 (security)

The requested stack said Next.js 14, but by December 2026 the 14.x line has
numerous unpatched advisories (`npm audit`: one critical and one high, with the
fix requiring a major upgrade). Shipping known-critical dependencies in a tool
that will control social accounts is not acceptable, so the dashboard uses
Next.js 16.5.1 with React 19. The App Router, TypeScript and Tailwind structure
is unchanged, and `npm run build` passes. Revisit only if a pinned 14.x is
required for a compatibility reason.

`NEXT_PUBLIC_API_URL` is inlined at build time, so the dashboard Dockerfile
takes it as a build arg rather than a runtime environment variable.

## D-012 Vault key management and deferred video-gen adapters

The vault master key (`AUTOREEL_MASTER_KEY`, base64 32 bytes) lives only in the
environment. If it is missing, vault endpoints return 503 with generation
instructions instead of falling back to a weak key. Provider keys are stored
per `(provider, owner_agent)` with ciphertext, nonce and key version so they can
be rotated; the API only ever returns metadata.

LLM/TTS/stock-image adapters are implemented for APIs with stable public
contracts (OpenAI, Anthropic, Gemini, ElevenLabs, Pexels, Pixabay). Video
generation vendors (Runway/Luma/Kling) change their APIs frequently and no
credentials or current specs are available in this environment, so the
registry returns a clear `UnknownProvider` for them rather than shipping
untested HTTP calls. The mock video provider keeps the pipeline fully testable;
a real adapter is one class in `shared/providers/adapters.py` once a vendor key
and spec are available.

Provider adapters accept an injectable `httpx.AsyncClient`, so their request and
response handling is tested offline with `httpx.MockTransport`.

## D-013 Handoff storage and per-service test boundaries

Agents exchange files only through `shared.storage.HandoffStorage`: a local
directory in development/tests (a shared volume in Compose) or S3-compatible
storage (MinIO locally, Cloudflare R2 in production). Handoff payloads are
written and read through `shared.handoff`, which validates the Pydantic
contracts on both ends.

Each service owns an `app` package, so all service tests cannot be imported into
one Python process. Every service has its own `pytest.ini` and runs
`pytest` from its own directory (in CI: one job per service). The root pytest
run covers `shared/` and `orchestrator/`; cross-service integration tests invoke
services separately.

## D-014 Control plane: kill switch, budget scopes, alerts and stuck jobs

- The kill switch is a row in `system_settings`; the scheduler and the beat
  fan-out tasks check it before dispatching. In-flight jobs finish.
- Budgets resolve **channel > agent > global** and spend is measured at the
  scope of the resolved limit (a channel cap counts that channel, an agent cap
  counts the agent everywhere, a global cap counts everything). At 100% a hard
  stop blocks dispatch; at the warn ratio an alert is raised.
- Alerts are deduplicated by a deterministic `dedupe_key` in `alert_events`,
  then delivered to Telegram or email when configured (log-only otherwise).
- Stuck jobs are **flagged and queued for review**, never auto-failed: a worker
  may have started an irreversible publish, so a human must inspect before any
  state is forced. The job payload remains the dead-letter record.
- Celery task names are globally unique and namespaced per service
  (`orchestrator.tasks.*`, `gatherer.tasks.*`, ...) because all agents share one
  Redis broker. Each agent listens on its own queue.

## D-015 Live mode is opt-in with conservative caps

The Publisher refuses real posting unless `PUBLISHER_LIVE_MODE=true`: the API
and queued tasks force a dry run, and the periodic tick does not dispatch at
all. Defaults are one post per account per day and a 120-minute gap. The
channel's `daily_quota` can only tighten the cap. Dry runs never transition a
job, write a publish log or touch handoff storage.

## D-016 Agent APIs require the dashboard JWT in Compose

Agent APIs are internal, but the dashboard calls Tester and Analytics directly.
`shared.runtime.create_service_app` therefore installs an optional bearer-token
gate (`REQUIRE_SERVICE_AUTH`, off by default so hermetic tests need no auth).
Compose sets it to true; the dashboard attaches its existing JWT. Nginx remains
the public entry point (see `infra/nginx/autoreel.conf`).

## D-017 One scheduler: the Orchestrator's Celery Beat

Only `orchestrator-beat` is run in Compose. It advances jobs, sweeps stuck work,
checks budgets and fans out ticks to the agent queues. Agent-local beat configs
exist for standalone development but must not run alongside the orchestrator
beat in one deployment.

## D-018 Known limitations are explicit

- Video-gen vendor adapters are deferred (D-012).
- Gatherer dedupe is exact cosine over a recent window rather than pgvector ANN;
  the pgvector image is ready for an index once volume justifies it.
- YouTube/Instagram analytics and several research sources are adapter shells
  until OAuth credentials exist.
- Playwright selectors track live web UIs and need maintenance.
- Docker was unavailable in the build environment (D-008).

## D-019 The scheduler never pre-transitions publishing

The Orchestrator owns only pre-publish transitions: `BRIEFED -> CREATING`,
`CREATED -> TESTING`, `REJECTED -> CREATING` (Creator remediation, guarded by the
two-retry budget) and `APPROVED -> SCHEDULED`. It deliberately does **not** move
`SCHEDULED -> PUBLISHING`: the Publisher reads the manifest's own schedule and
owns that transition. Pre-transitioning made the Publisher treat the job as a
crashed attempt and refuse forever. The stuck-job sweeper also ignores
APPROVED/SCHEDULED jobs whose publish time is still in the future.

## D-020 Connected accounts gate the Publisher

`/accounts` stores only a platform, a profile reference and a login state; the
actual cookies live in the persistent browser profile on disk. Before launching
a browser the Publisher refuses `expired`, `logged_out` and `captcha` states and
alerts. A successful publish marks the account `logged_in`; a CAPTCHA/2FA stop
marks it `captcha`/`expired` for a human.

## D-021 Daily instructions steer but never bypass verification

Owner instructions are stored per channel (or globally) and for a date, then
injected into the Gatherer's angle prompt for that day. They change emphasis,
not evidence rules: claims still need independent sources. Force-make from an
idea writes a valid but explicitly unverified brief (`risk_notes` says so), so
the Tester must send it to human review.

## D-022 One provider factory for every agent

`shared.providers.factory` resolves an agent's configured primary/fallback
adapter from `agent_provider_configs` plus a key from `<PROVIDER>_API_KEY` or the
encrypted vault. Gatherer and Tester use it when no provider is injected;
Creator already had the equivalent logic. If nothing is configured, agents keep
their deterministic heuristic or mock fallbacks. `shared.providers.factory` is
imported directly (not re-exported from the providers package) to avoid a
models/providers import cycle.
