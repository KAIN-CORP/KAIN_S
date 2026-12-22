# Publisher (P7)

Browser agent that posts approved AutoReel videos "like a human" through
Playwright persistent profiles. It never creates videos and never calls
platform APIs -- it drives the real web UI.

> **Platform-terms warning.** Automating posts can violate YouTube's and
> Instagram's terms of service and put accounts at risk (rate limits, warnings,
> bans). Start with a **test account**, keep the daily cap low, keep the minimum
> gap generous, and only publish content you own or have licensed. The
> Publisher never bypasses CAPTCHAs, 2FA, "unusual activity" checks or login
> prompts: it stops, screenshots the page and alerts the owner.

## Layout

```
publisher/
  app/
    main.py            FastAPI app (shared.runtime.create_service_app)
    api.py             POST /api/v1/publish/{job_id}, GET /api/v1/publish/logs
    worker.py          Celery app on the "publisher" queue + beat schedule
    tasks.py           publisher.tasks.publish_job / publisher.tasks.publish_tick
    service.py         publish orchestration, idempotency, transitions, artifacts
    loop.py            vision loop (one action per screenshot, hard limits)
    safety.py          daily post cap + minimum gap
    alerts.py          structured log always, optional Telegram
    media.py           locate video/thumbnail in ready/ or ready_test/
    runtime.py         driver factory + vision provider + alerter
    login.py           one-time manual login CLI
    browser/base.py    BrowserDriver protocol, MockBrowserDriver, PlaywrightDriver
    flows/youtube.py   Studio upload -> ... -> Publish
    flows/instagram.py Reels upload -> ... -> Share
  profiles/<account>/  persistent browser profiles (git-ignored, NEVER commit)
  tests/               hermetic suite (MockBrowserDriver + MockVision)
```

## One-time manual login (required before the first real publish)

Profiles live outside the repo in `publisher/profiles/<account>/` and are
git-ignored. They contain live session cookies: never commit, copy or share
them, and never log their contents.

From `publisher/`, with the venv active:

```powershell
..\.venv\Scripts\python -m app.login --platform youtube --account main
..\.venv\Scripts\python -m app.login --platform instagram --account main
```

A **headed** browser opens with a persistent profile. Sign in by hand --
including any 2FA or CAPTCHA that the platform shows -- then press Enter in the
terminal. The profile is saved and reused by every later publish. If a profile
expires, rerun the same command. `ConnectedAccount.profile_ref` selects the
profile name; without a row the Publisher falls back to
`<platform>-<channel_id>`. In Docker, mount `publisher/profiles` as a volume so
the login survives container rebuilds.

## Flow

- The worker consumes `ready/<job_id>/manifest.json` only when
  `manifest.status == approved` and `scheduled_at` has passed.
- Fixed fingerprint for every account: 1440x900 viewport, Chrome user agent,
  UTC timezone, `en-US` locale, human-like pauses and typing delays.
- YouTube Studio: Create -> Upload -> title -> description -> thumbnail ->
  audience -> altered-content disclosure -> visibility/schedule -> Publish.
- Instagram: Create -> Reel -> upload -> crop/edit -> caption + hashtags ->
  cover -> Share.
- `dry_run` runs every step except the final Publish/Share click and never
  transitions the job, writes a PublishLog or touches the handoff storage.
- Success requires a URL: `published/<job_id>/{manifest.json,publish_log.json}`
  plus a `PublishLog` row with URL, screenshots and timestamps, and the
  transition `SCHEDULED -> PUBLISHING -> PUBLISHED`.
- Failure: `failed/<job_id>/error.json` and `PUBLISHING -> FAILED`.
  CAPTCHA/2FA/unusual activity/login: the job **stays in PUBLISHING**, an alert
  is sent and a human must inspect the account.

## Vision loop

Each iteration takes a screenshot and asks the vision provider for exactly one
action as JSON `{action, selector?, text?, reason}`. Hard limits:

| Limit | Default | Behaviour |
| --- | --- | --- |
| Domain allowlist | `studio.youtube.com`, `youtube.com`, `instagram.com` | navigation refused before it happens |
| Max actions | 40 | `MaxActionsExceeded` |
| Per-job timeout | 900 s | `JobTimeout` |
| Loop detection | same action + selector 3x | `LoopDetected` |
| CAPTCHA / 2FA / login / unusual activity | -- | `HumanInterventionRequired`: screenshot, alert, stop |

## Safety rails

- **Idempotency**: a job already `PUBLISHED`/`TRACKING`, an existing successful
  `PublishLog`, or a `STARTED` PublishLog (in flight or crashed mid-publish)
  means the job is skipped, never re-posted. The job row is locked
  (`SELECT ... FOR UPDATE` on PostgreSQL) while publishing.
- **Daily cap per account**: successful publishes today vs the configured cap,
  tightened by `Channel.daily_quota`. Over the cap the job is deferred, not
  failed.
- **Minimum gap**: refuses to post too soon after the previous success.
- **One retry**: a failed attempt is retried once, but only when the final
  Publish/Share click was not reached. After the final click the Publisher
  never retries -- it alerts a human instead.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/publish/{job_id}?dry_run=true&sync=true` | run synchronously |
| POST | `/api/v1/publish/{job_id}` | queue on the `publisher` Celery queue |
| GET | `/api/v1/publish/logs?job_id=&limit=` | recent publish logs |
| GET | `/healthz` | liveness |

The API returns `404` for an unknown job or missing manifest and `409` for a
manifest that is not approved (or not due on a real run).

## Celery

- Queue: `publisher`
- `publisher.tasks.publish_job` -- publish one job (`job_id`, `dry_run`)
- `publisher.tasks.publish_tick` -- periodic scan of `ready/` for approved,
  due manifests; dispatches `publish_job` (beat schedule, every 60 s)

```powershell
celery -A app.worker.celery worker --loglevel=INFO --queues publisher
celery -A app.worker.celery beat --loglevel=INFO
```

## Configuration

Shared values (`DATABASE_URL`, `REDIS_URL`, `HANDOFF_DIR`, ...) come from
`shared.config`. Publisher-specific values use the `PUBLISHER_` prefix:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PUBLISHER_BROWSER` | `playwright` | `playwright` or `mock` |
| `PUBLISHER_HEADLESS` | `true` | headless browser |
| `PUBLISHER_PROFILES_DIR` | `profiles` | profile root |
| `PUBLISHER_SCREENSHOTS_DIR` | `screenshots` | screenshot root |
| `PUBLISHER_VISION_PROVIDER` | `mock` | vision adapter name |
| `PUBLISHER_MAX_ACTIONS` | `40` | vision loop budget |
| `PUBLISHER_JOB_TIMEOUT_SECONDS` | `900` | per-job timeout |
| `PUBLISHER_LIVE_MODE` | `false` | enables real posting; off forces dry runs |
| `PUBLISHER_DAILY_POST_CAP` | `1` | posts per account per day |
| `PUBLISHER_MIN_GAP_MINUTES` | `120` | gap between posts |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | -- | optional alerts |

Live mode is **off by default**: API and queued publishes are forced into a dry
run, and the periodic tick dispatches nothing. Only set `PUBLISHER_LIVE_MODE=true`
after a successful dry run on a test account. `PUBLISHER_DAILY_POST_CAP` and the
channel's `daily_quota` both apply; the smaller wins.

## Run locally

```powershell
..\.venv\Scripts\python -m uvicorn app.main:app --port 8010
```

## Tests

Hermetic: `MockBrowserDriver` + `MockVision`, no browser, no network.

```powershell
..\.venv\Scripts\python -m pytest -q
```

The suite covers the YouTube dry run stopping before Publish, CAPTCHA stop +
alert, loop detection, domain allowlist rejection, idempotent no-double-post,
daily cap deferral, successful publish transitions/artifacts, retry-then-fail,
human-intervention handling, alerts and API endpoints.

## Limitations

- Platform selectors are best-effort against the current web UIs and will need
  updating when YouTube/Instagram change their markup.
- The vision provider defaults to `mock`; a real vision adapter needs a key
  and is wired through `shared.providers`.
- Scheduling uses the platform's own schedule UI when `scheduled_at` is in the
  future, otherwise it publishes publicly.
- The API has no authentication of its own in this milestone: keep it on the
  internal network behind the orchestrator/nginx.
- Playwright browsers are installed in the Docker image
  (`playwright install --with-deps chromium`); the test suite never needs them.
