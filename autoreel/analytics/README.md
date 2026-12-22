# Analytics + learning loop (P9)

Collects performance for every published video and feeds what works back into
the Gatherer and Creator.

- Snapshots at **1 h, 24 h and 7 d**: views, watch time, likes, comments, CTR
  (`analytics` table, `AnalyticsSnapshot`).
- Per-channel insights: topic types, hook styles, length buckets, publish hours.
- Weekly JSON + Markdown report with optional Telegram/email delivery.
- The Gatherer favours topics/formats that performed; the Creator adjusts
  hooks and pacing.

## Layout

```
analytics/
  app/
    main.py        FastAPI app (shared.runtime.create_service_app)
    db.py          engine + request-scoped session
    worker.py      Celery app on the "analytics" queue + beat schedule
    tasks.py       analytics.tasks.collect_tick / analytics.tasks.weekly_report
    collector.py   window selection + idempotent snapshot writes
    insights.py    per-channel ranking + insights/<channel_id>.json
    report.py      weekly JSON/Markdown report
    delivery.py    optional Telegram/email delivery (log-only fallback)
    schemas.py     ChannelInsights / WeeklyReport contracts
    sources/       AnalyticsSource protocol, mock, YouTube + Instagram shells
  tests/           hermetic pytest suite (SQLite in-memory, mock sources)
```

## How snapshots are collected

`app.collector.published_video_pairs` joins `publish_logs` (status
`published`, non-empty `url`) with `videos` on `job_id`. A video published to
two platforms is collected once per platform.

### Window markers and idempotency (no schema change)

The `analytics` table has no window column, so the window is encoded in
`snapshot_at`: for a publish time `P` the snapshot for window `W` is stored
with exactly `snapshot_at = P + W`. Before inserting, the collector runs an
existence query on `(video_id, platform, snapshot_at)`; rerunning at any time
creates no duplicates. `created_at` still records when the row was actually
collected.

A window is due when `now >= P + W`. Source counters are cumulative, so a
late run backfills every missed window with the latest values ("≥ 1 h" rather
than an exact 1 h snapshot); insights always use the latest snapshot per
`(video, platform)`, so a video is never double-counted. Window names are
configurable (`ANALYTICS_WINDOWS=1h,24h,7d`).

## Learning-loop contract

`insights/<channel_id>.json` is written through `shared.handoff.write_json`
and read by the Gatherer with
`shared.handoff.read_json(storage, f"insights/{channel_id}.json")`:

```json
{
  "kind": "channel_insights",
  "schema_version": 1,
  "channel_id": "…",
  "generated_at": "2026-12-13T12:00:00Z",
  "sample_size": 12,
  "window_days": null,
  "ranked_topics": [
    {"value": "mystery", "sample_size": 5, "avg_views": 8123.4,
     "avg_watch_time_seconds": 95000.0, "avg_ctr": 0.061,
     "avg_engagement_rate": 0.052, "score": 9012.3}
  ],
  "ranked_hooks": [], "ranked_lengths": [], "ranked_publish_hours": [],
  "best_topic": "mystery", "best_hook": "question",
  "best_length": "30-60s", "best_publish_hour": "18:00",
  "recommendations": ["Best hook style: 'question' averages …"]
}
```

Dimensions come from `Video.metadata_` (`topic_type`, `hook_style`,
`length_bucket` or `duration_seconds`, `publish_hour`) and, for publish hour,
from `publish_logs.published_at`. Ranking score per video:

```
engagement_rate = (likes + comments) / views     (0 when views = 0)
score           = views * (1 + engagement_rate) * (1 + ctr)
```

`ctr` is a fraction (0.05 = 5%). Groups are ranked by mean score, then mean
views, then value.

## Weekly report

`reports/weekly-<YYYY-MM-DD>.json` and `reports/weekly-<YYYY-MM-DD>.md` cover
snapshots whose window marker falls in the last seven days: totals, top
videos, per-channel summaries, best hook/topic/length/publish hour and
recommendations. Delivery uses Telegram or SMTP when configured; otherwise it
logs `weekly_report_delivery_skipped`.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/healthz` | liveness |
| POST | `/api/v1/analytics/collect?sync=true` | collect now (sync) or enqueue `collect_tick` |
| GET | `/api/v1/analytics/channels/{channel_id}/insights` | learning-loop payload |
| GET | `/api/v1/analytics/weekly-report` | weekly report JSON (`?format=md` for Markdown) |

## Celery

Queue: `analytics`. Explicit, globally unique task names:

| Task | Schedule |
| --- | --- |
| `analytics.tasks.collect_tick` | hourly (snapshots + insights) |
| `analytics.tasks.weekly_report` | Mondays 09:00 UTC (report + delivery) |

## Configuration

Shared settings (`DATABASE_URL`, `REDIS_URL`, `HANDOFF_DIR`, …) come from
`shared.config.Settings`. Analytics adds (`ANALYTICS_` prefix):

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANALYTICS_SOURCE` | `mock` | `mock` or `live` (platform adapter shells) |
| `ANALYTICS_WINDOWS` | `1h,24h,7d` | snapshot windows |
| `ANALYTICS_INSIGHTS_PREFIX` | `insights` | storage prefix for insight files |
| `ANALYTICS_REPORTS_PREFIX` | `reports` | storage prefix for reports |
| `ANALYTICS_TELEGRAM_BOT_TOKEN` / `_CHAT_ID` | – | Telegram delivery |
| `ANALYTICS_SMTP_HOST` / `_PORT` / `_USERNAME` / `_PASSWORD` | – | email delivery |
| `ANALYTICS_REPORT_EMAIL_FROM` / `_TO` | – | email envelope |

Live sources read `YOUTUBE_API_KEY`, `YOUTUBE_CHANNEL_ID`,
`YOUTUBE_OAUTH_REFRESH_TOKEN`, `INSTAGRAM_ACCESS_TOKEN` and
`INSTAGRAM_BUSINESS_ACCOUNT_ID` from the environment when selected.

## Local development and tests

```powershell
cd analytics
..\.venv\Scripts\python -m pytest -q
```

The suite is hermetic: SQLite in-memory, `MockAnalyticsSource`, and
`LocalStorage` under `tmp_path`. No network, keys or Docker.

## Limitations

- The YouTube Analytics and Instagram adapters are **shells**: they raise a
  clear "not configured" error without credentials and do not fabricate vendor
  HTTP details. Real API integration needs keys and a current vendor spec.
- The analytics HTTP API is unauthenticated like `/healthz`; put it behind the
  orchestrator/nginx auth layer before exposing it publicly.
- `channel_insights` is a handoff JSON contract, not a database table (no
  schema change outside `shared/`).
- Telegram/email delivery is covered by tests only for the log fallback and an
  injected HTTP client; real delivery needs credentials.
- Docker is not available in the build environment, so the Dockerfile is
  delivered but not executed.
