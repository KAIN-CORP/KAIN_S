# Creator (P3 + P8)

Video production agent. Consumes a validated `brief.json` and produces a
finished video package in handoff storage. It never publishes.

```
brief.json ──> SCRIPT ──> VOICE ──> VISUALS ──> CAPTIONS ──> ASSEMBLE
                                                            │
                                      THUMBNAIL/METADATA <──┘
                                                │
                                            HANDOFF ──> ready_test/<job_id>/
                                                         video.mp4 thumbnail.jpg
                                                         script.json manifest.json
                                                         + job CREATING -> CREATED
```

## Pipeline stages

Each stage is a plain function in `app/pipeline/` and a retryable Celery task
(`creator.tasks.<stage>`). Stage artifacts are persisted in
`CREATOR_WORK_DIR/<job_id>/`, so a worker can restart at any stage.

| Stage | Module | What it does |
| --- | --- | --- |
| SCRIPT | `pipeline/script.py` | LLM via `shared.providers`; strict-JSON parse, repair, deterministic template fallback. Enforces 9:16/30-60 s (shorts) or 16:9/5-12 min + chapters (longs). |
| VOICE | `pipeline/voice.py` | TTS per scene with the channel's voice. Mock writes placeholder audio. |
| VISUALS | `pipeline/visuals.py` | Video provider per scene for shorts, image provider for longs; writes `assets_ledger.json` with license/source/cost. |
| CAPTIONS | `pipeline/captions.py` | Optional Whisper adapter (lazy import) with deterministic word-timing fallback; writes `captions.srt`. |
| ASSEMBLE | `pipeline/assemble.py` | `Assembler` protocol: `FFmpegAssembler` (subprocess, only if `ffmpeg` exists) or `MockAssembler`. |
| THUMBNAIL/METADATA | `pipeline/metadata.py` | Title variants, description, hashtags, thumbnail via image provider. |
| HANDOFF | `pipeline/handoff.py` | Writes `ready_test/<job_id>/{video.mp4,thumbnail.jpg,script.json,manifest.json}`; manifest validated against `shared.schemas.Manifest`; transitions the job CREATING -> CREATED with an `AuditLog` row. |

## API

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/api/v1/videos/{job_id}/produce` | Queues `creator.tasks.produce_job` (202). `?sync=true` runs inline (200) for dev/tests. |
| GET | `/api/v1/videos/{job_id}` | Job summary + latest `Video` row. |
| GET | `/healthz` | Liveness probe from `shared.runtime.create_service_app`. |

The produce endpoint is idempotent for CREATED jobs, moves BRIEFED jobs to
CREATING (audited), and routes REJECTED jobs through remediation.

## Rejection remediation

The Tester writes `rejected/<job_id>/{test_report.json,fix_instructions.txt}`.
`app/pipeline/remediation.py` maps each failing check to the earliest stage
that can fix it and re-runs its dependents:

| Check | Stages |
| --- | --- |
| technical | assemble, handoff |
| factual / legal / policy / originality | script + all downstream |
| metadata / ai_disclosure | metadata, handoff |
| copyright | visuals, assemble, handoff |

The digest of report + instructions is stored in `remediation.json`; re-running
the same rejection for a CREATED job is a no-op. The `REJECTED -> CREATING`
transition respects the shared retry budget (max 2 retries).

## Providers and secrets

Routing comes from `agent_provider_configs` (`agent="creator"`, one row per
capability). Keys are read from `CREATOR_<PROVIDER>_API_KEY` /
`<PROVIDER>_API_KEY` or decrypted from the vault (`secrets` table +
`AUTOREEL_MASTER_KEY`). If a key or adapter is missing, the deterministic mock
provider is used -- development needs no credentials. Keys are never logged.

## Configuration

Shared settings come from `shared.config` (`DATABASE_URL`, `REDIS_URL`,
`HANDOFF_DIR`, `STORAGE_BACKEND`, ...). Creator-specific settings use the
`CREATOR_` prefix:

| Variable | Default | Meaning |
| --- | --- | --- |
| `CREATOR_WORK_DIR` | `./work` | Intermediate artifacts, one dir per job. |
| `CREATOR_ASSEMBLER` | `auto` | `auto`, `ffmpeg` or `mock`. |
| `CREATOR_CAPTIONS` | `auto` | `auto`, `whisper` or `mock`. |
| `CREATOR_WHISPER_MODEL` | `base` | Whisper model size when installed. |

## Running

From the repository root (PowerShell):

```powershell
# Make shared/ importable outside the container.
$env:PYTHONPATH = (Get-Location).Path

# API (http://localhost:8001)
.venv\Scripts\uvicorn app.main:app --app-dir creator --reload --port 8001

# Worker (queue "creator"); --pool=solo is the reliable Windows dev mode.
cd creator
..\.venv\Scripts\celery -A app.worker.celery worker -Q creator -l INFO --pool=solo
```

Celery task names are globally unique and prefixed with the service:
`creator.tasks.produce_job`, `creator.tasks.produce_tick`,
`creator.tasks.remediate_job`, and one per stage (`creator.tasks.script`,
`creator.tasks.voice`, `creator.tasks.visuals`, `creator.tasks.captions`,
`creator.tasks.assemble`, `creator.tasks.metadata`, `creator.tasks.handoff`).

## Tests

```powershell
cd creator
..\.venv\Scripts\python -m pytest -q
```

Tests are hermetic: SQLite in-memory, local handoff storage under `tmp_path`,
mock providers, `MockAssembler`. No network, Redis, FFmpeg or API keys.

## Limitations

- `FFmpegAssembler` is implemented but cannot be exercised in this environment
  (no FFmpeg binary); tests cover `MockAssembler` only.
- Whisper captions require an optional package and real audio; the mock word
  timings are the tested path.
- No real video-generation adapter exists yet in `shared.providers`; the mock
  video provider keeps the pipeline testable (see `DECISIONS.md` D-012).
- The API is an internal service endpoint without authentication, matching the
  P3 scope; it should sit behind the orchestrator/network boundary.
- S3 handoff storage needs `boto3` at runtime (not in `requirements.txt`); the
  local filesystem backend is the default.
