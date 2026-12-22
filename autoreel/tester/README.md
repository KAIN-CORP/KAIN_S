# Tester (P4)

Independent QA and compliance gate. It reads the Creator handoff, runs eight
pluggable checks, writes a strict `TestReport` and decides whether the job is
approved, rejected or sent to a human. It never creates or publishes content.

Every report is labelled **"Automated risk check, not legal advice."**

## Pipeline position

```
Creator -> ready_test/<job_id>/{manifest,script}.json + video.mp4 + thumbnail.jpg
        -> TESTER (8 checks + decision engine)
        -> ready/<job_id>/manifest.json      (all pass)
        -> rejected/<job_id>/...             (any fail, retries left)
        -> review_queue + NEEDS_REVIEW      (warn, sensitive topic, retries exhausted)
```

## Checks

Each check is a module in `app/checks/` returning a
`shared.schemas.test_report.TestCheck` (`name`, `verdict`, `reasons`,
timezone-aware `timestamps`). `app/registry.py` holds the registry; adding one is
a module plus `@register_check(CheckName.X)`.

| Check | What it does |
| --- | --- |
| `technical` | video/thumbnail exist and are non-empty, container hints, ffprobe (only if installed) for duration/streams/aspect, captions and scene plan |
| `factual` | `facts_used` vs brief `key_facts`, unsourced-claim phrasing, optional independent LLM review (mock fallback) |
| `copyright` | asset license ledger from `script.json`, missing/unlicensed assets, excessive quotation |
| `legal_defamation` | allegations about named people without sources, PII leaks, privacy terms, minors |
| `platform_policy` | configurable banned-word scan (hate/harassment/violence/medical/elections/spam), channel banned topics, operator blocklist, misleading claims |
| `ai_disclosure` | `manifest.ai_disclosure` must be true for synthetic content |
| `metadata` | title/description/hashtag limits, clickbait mismatch, blocklisted words, manifest vs script title |
| `originality` | Jaccard similarity against recent `Video.script` rows and recent channel brief topics |

## Decision engine (`app/decide.py`)

- any `fail` -> `rejected/<job_id>/{manifest.json,test_report.json,fix_instructions.txt}`
  and `TESTING -> REJECTED` (consumes one Creator retry);
- retry budget exhausted -> `TESTING -> NEEDS_REVIEW` + `ReviewQueueItem`;
- only `warn` -> `NEEDS_REVIEW` + `ReviewQueueItem`. Auto-approving warnings is
  **OFF** (`AUTO_APPROVE_WARNS = False`, `TesterSettings.auto_approve_warns`);
- all `pass` -> `manifest.status = approved`, written to `ready/<job_id>/` (and
  back to `ready_test/`), `TESTING -> APPROVED`, `Video.status = approved`;
- sensitive topics (brief or manifest `risk_notes`) always go to a human.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/healthz` | liveness |
| POST | `/api/v1/tests/{job_id}/run?sync=true` | run the gate inline (`sync=false` enqueues on the `tester` queue) |
| GET | `/api/v1/tests/{job_id}/report` | latest persisted report |
| GET | `/api/v1/review` | pending review items with job/video summary |
| POST | `/api/v1/review/{job_id}/decision` | `{decision: "approve"\|"reject", notes, reviewer_id?}` |

The API is an internal service: authentication/authorization is handled by the
orchestrator/gateway. Review decisions write `AuditLog` rows with the optional
`reviewer_id` in the details.

## Configuration

Shared settings (database, Redis, storage) come from `shared.config.Settings`.
Tester-only knobs live in `app/config.py` (`TesterSettings`):

| Env var | Default | Meaning |
| --- | --- | --- |
| `TESTER_EXTRA_BLOCKED_WORDS` | empty | comma-separated blocklist (a hit is a fail) |
| `TESTER_AUTO_APPROVE_WARNS` | `false` | deliberately auto-approve warnings |

## Run

```bash
pip install -r requirements.txt -r ../requirements-dev.txt
uvicorn app.main:app --port 8001
celery -A app.worker.celery worker --loglevel=info -Q tester
```

Celery task names are service-prefixed (`tester.tasks.run_tests`) because every
service ships an `app` package; the queue is `tester`.

## Tests

```bash
..\.venv\Scripts\python -m pytest -q
```

Hermetic: SQLite in-memory, local storage under `tmp_path`, text placeholder
media, mock providers. No network, keys or Docker.

## Limitations

- Defamation/legal heuristics are best-effort signal detection, not legal
  review; sensitive topics always reach a human.
- ffprobe stream validation is skipped when the binary is unavailable or the
  file is placeholder media; existence/size/extension checks still run.
- Copyright has no reverse-image search or audio fingerprinting yet; it relies
  on the asset license ledger supplied by the Creator.
- The optional LLM factual review degrades to heuristics when no provider is
  configured or its answer is unparsable.
