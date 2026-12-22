# Gatherer (P5)

Research agent of AutoReel. It finds what is worth making, verifies it against
independent sources and writes the creation brief. It never makes videos.

```
COLLECT -> SCORE -> DEDUPE -> VERIFY -> ANGLE -> BRIEF
```

Each stage is a small function in `app/` so it can be tested without a network,
database or worker:

| Stage   | Module          | What it does                                                   |
| ------- | --------------- | -------------------------------------------------------------- |
| COLLECT | `sources/`      | Pull raw items from RSS, Hacker News, Wikipedia, Reddit, Trends and the shared ResearchProvider |
| SCORE   | `scoring.py`    | Weighted 0-100 ranking (see below)                              |
| DEDUPE  | `dedupe.py`     | Cosine similarity over token-frequency vectors vs recent topics |
| VERIFY  | `verify.py`     | 2+ independent source domains per confirmed claim               |
| ANGLE   | `angle.py`      | LLM hook/angle, deterministic template fallback                 |
| BRIEF   | `briefing.py`   | Build and validate `shared.schemas.Brief`                       |

`app/research.py:run_research(channel_id, db)` runs the pipeline and persists the
result. `app/tasks.py` wraps it in Celery.

## Layout

```
gatherer/
  app/
    main.py            FastAPI app (create_service_app("gatherer", ...))
    worker.py          Celery app, queue "gatherer", 6h research tick
    tasks.py           gatherer.tasks.research_channel / research_tick
    research.py        run_research service: quota, pipeline, persistence
    pipeline.py        COLLECT/SCORE/DEDUPE/VERIFY/ANGLE/BRIEF orchestration
    sources/           Source protocol + RSS/HN/Wikipedia/Reddit/Trends/Research/Mock
    scoring.py         weights and score components
    dedupe.py          cosine similarity and duplicate lookup
    verify.py          domain-independence rule, risk notes
    angle.py           LLM/template hook+angle
    briefing.py        Brief construction
    insights.py        learning-loop input from handoff storage
    db.py              lazy engine/session
  tests/               hermetic pytest suite
```

## Sources

A source is anything with `name` and `async def collect(channel) -> list[RawItem]`
(`app/sources/base.py`). Every HTTP source accepts an injectable
`httpx.AsyncClient`, which is how the tests run offline with
`httpx.MockTransport`.

| Source            | Adapter                     | Input                                                        |
| ----------------- | --------------------------- | ------------------------------------------------------------ |
| RSS / news feeds  | `RSSSource`                 | `posting_schedule.rss` (or `sources.rss`) URLs, stdlib `ElementTree` (RSS 2.0 + Atom) |
| Hacker News       | `HackerNewsSource`          | Algolia API, channel queries                                 |
| Wikipedia         | `WikipediaSource`           | MediaWiki search API                                          |
| Reddit            | `RedditSource`              | public `search.json` per subreddit                             |
| Google Trends     | `GoogleTrendsSource`        | pluggable `TrendsProvider`; **mock by default, never scraped** |
| YouTube / search  | `ResearchSearchSource`      | any `shared.providers.ResearchProvider`                        |
| Tests / demos     | `MockSource`                | fixed `RawItem`s                                              |

Per-channel source configuration lives in `channels.posting_schedule` (no new
columns):

```json
{
  "format": "short",
  "target_length": 45,
  "queries": ["lost colony", "lighthouse mysteries"],
  "rss": ["https://example.com/mysteries/feed.xml"],
  "subreddits": ["mysteries", "UnresolvedMysteries"]
}
```

A real Google Trends provider only has to implement
`async def interest(keyword) -> float | None`; the default
`MockTrendsProvider` keeps development deterministic and offline.

## Scoring (0-100)

| Component             | Weight | Higher is better because                                  |
| --------------------- | ------ | --------------------------------------------------------- |
| trend velocity        | 0.18   | engagement signal, recency bonus under 24h                |
| search demand         | 0.15   | corroboration across items + an explicit search query     |
| competition           | 0.10   | less near-duplicate coverage                              |
| freshness             | 0.15   | exponential decay (72h half-life-ish)                      |
| story strength        | 0.12   | headline length, question/hook markers, summary           |
| monetization safety   | 0.12   | sensitive topics are penalised                            |
| legal risk            | 0.10   | **inverse** of defamation/privacy language risk            |
| channel fit           | 0.08   | niche/audience overlap; banned topics force 0              |

`legal_risk` is stored as the component "100 - risk", so every column reads
"higher is better" even though the underlying risk is lower-is-better.

Analytics insights add a bounded adjustment (max ±20) on top of the weighted
score.

## Dedupe

`dedupe.py` tokenises topics (stopwords removed), builds term-frequency vectors
and computes cosine similarity. A candidate is skipped when it is at or above
the threshold against any recent Idea topic or brief topic:

- threshold: `GATHERER_DEDUPE_THRESHOLD` (default **0.85**)
- window: the last `GATHERER_RECENT_TOPICS_LIMIT` ideas + briefs (default 100)
- the pipeline tries the next-best candidate before giving up

**Scale limitation:** pgvector ANN in PostgreSQL would be the right long-term
index, but the shared database schema is outside this service's boundary in
this phase, so dedupe is an in-process comparison over a bounded window.
Moving it into PostgreSQL later only requires replacing `find_duplicate` with a
query; the rest of the pipeline is unchanged.

## Verification

`verify.py` enforces the contract rule:

- a `KeyFact` is **CONFIRMED** only with sources from **2+ distinct domains**
  (`GATHERER_MIN_CONFIRMING_DOMAINS`, clamped to a minimum of 2);
- same-domain duplicates do not count as independent;
- one-source claims become **UNCONFIRMED** and are prefixed
  `Alleged (single-source theory):`;
- claims with no usable URL are dropped;
- claim text is generated from the topic plus distinctive keywords in our own
  words -- source sentences are never copied;
- sensitive subjects (medical, legal, violence, financial, ...) add mitigation
  notes to `Brief.risk_notes`.

## Angle and brief

`angle.py` asks an `LLMProvider` for `{"hook", "angle"}` JSON. With no provider,
an invalid response or a provider error, it falls back to a deterministic
template. `briefing.py` builds the strict `Brief` contract: format/target length
from the channel, hashtags, keywords, visual suggestions, deadline (6h short /
24h long by default), `trend_score`, and validates it by round-tripping through
JSON.

## Persistence and quota

`run_research` performs, in one transaction:

1. count today's `BriefRecord`s and skip when `Channel.daily_quota` is reached;
2. create the `Idea` (status `ACCEPTED`, score and supporting sources);
3. create `BriefRecord` with `id = brief.brief_id`, `payload = brief.json`,
   `status = READY`;
4. create (or reuse) a `Job` with a deterministic idempotency key;
5. `apply_transition(IDEA -> BRIEFED)` and write an `AuditLog` row;
6. write `briefs/<brief_id>.json` through `shared.handoff`.

## Learning loop

If Analytics wrote `insights/<channel_id>.json` into handoff storage, the
Gatherer reads it (no schema change):

```json
{
  "topic_boosts": {"roanoke": 6},
  "avoid_topics": ["celebrity gossip"],
  "format_multipliers": {"short": 1.05},
  "top_topics": ["roanoke"],
  "top_formats": ["short"]
}
```

Unknown keys are ignored, adjustments are bounded, and a missing/corrupt file
simply means no adjustment.

## API

| Method | Path                                   | Purpose                                      |
| ------ | -------------------------------------- | -------------------------------------------- |
| GET    | `/healthz`                             | liveness                                     |
| POST   | `/api/v1/research/run`                 | `{"channel_id": "..."}`; queues Celery, `?sync=true` runs inline |
| GET    | `/api/v1/ideas?channel_id=&status=`    | list ideas                                   |
| GET    | `/api/v1/research/briefs/{brief_id}`   | one persisted brief (validated `brief.json`)  |

The service is internal (called by the Orchestrator/dashboard); authentication is
the Orchestrator's concern and is not duplicated here.

## Celery

Queue: `gatherer` (set by `shared.runtime.create_celery_app`).

| Task name                          | Trigger                | Behaviour                                  |
| ---------------------------------- | ---------------------- | ------------------------------------------ |
| `gatherer.tasks.research_channel`  | one channel_id         | runs `run_research`, retries twice          |
| `gatherer.tasks.research_tick`     | beat every 6 hours     | queues `research_channel` for every active channel |

Task names are explicit and globally unique -- never the default
`app.tasks.*`.

## Configuration

Shared settings (`.env`): `DATABASE_URL`, `REDIS_URL`, `HANDOFF_DIR`,
`STORAGE_BACKEND`, S3 settings, `LOG_LEVEL`.

Gatherer-specific (`GATHERER_` prefix, defaults in `app/config.py`):
`DEDUPE_THRESHOLD`, `RECENT_TOPICS_LIMIT`, `MAX_ITEMS_PER_SOURCE`,
`MAX_CANDIDATES`, `MAX_CLAIM_CANDIDATES`, `MAX_KEY_FACTS`,
`MIN_CONFIRMING_DOMAINS`, `BRIEF_DEADLINE_HOURS`, `BRIEF_DEADLINE_HOURS_LONG`,
`SHORT_TARGET_LENGTH`, `LONG_TARGET_LENGTH`, `SOURCE_TIMEOUT_SECONDS`.

## Running and testing

From `gatherer/` on Windows PowerShell:

```powershell
# tests (hermetic: SQLite in-memory, mock sources, MockTransport, tmp storage)
..\.venv\Scripts\python -m pytest -q

# API
$env:PYTHONPATH = ".."
..\.venv\Scripts\uvicorn app.main:app --reload

# worker (needs Redis)
$env:PYTHONPATH = ".."
..\.venv\Scripts\celery -A app.worker.celery worker -Q gatherer --loglevel=info
```

`pytest.ini` sets `pythonpath = . ..` because `shared/` is a plain package at the
repo root (not installed into the venv).

Docker (build from the repo root): `docker build -f gatherer/Dockerfile .`

## Tests

`tests/` covers scoring weights/ordering, dedupe thresholds, the verification
domain rule, every HTTP source with `httpx.MockTransport`, the end-to-end run
(Idea + BriefRecord + Job + audit + valid handoff), LLM fallback, insights and
daily quota.

## Limitations

- Google Trends ships as an interface plus mock; a live provider is a
  deployment decision (no scraping).
- Reddit uses the public JSON endpoints and is subject to their rate limits.
- X/Twitter trends are not implemented (key-dependent, deferred).
- Research budget caps (P6) are not enforced here.
- Database migrations are owned by the Orchestrator/infra phase, not this
  service.
- The queued (`?sync=false`) path needs Redis; tests exercise the sync path.
