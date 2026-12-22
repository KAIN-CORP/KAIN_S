# Shared contracts

Everything services agree on lives here. Import it with the repository root on
`PYTHONPATH` (containers set `PYTHONPATH=/app`; pytest sets `pythonpath`).

| Module              | Contents                                                        |
| ------------------- | --------------------------------------------------------------- |
| `state_machine.py`  | Job states, allowed transitions, retry budget, idempotency keys |
| `schemas/`          | Strict `brief.json`, `manifest.json`, `test_report.json`        |
| `db/`               | SQLAlchemy models for every core table + session helpers        |
| `providers/base.py` | LLM/research/TTS/video/image/vision provider interfaces          |
| `auth.py`           | PBKDF2 password hashing, JWT create/decode                       |
| `crypto.py`         | AES-GCM helpers for the secrets vault                            |
| `config.py`         | Environment-backed settings shared by all services              |
| `logging.py`        | Structured JSON logging                                         |

## Rules

- Handoff payloads are validated at every boundary; unknown fields are rejected.
- Never assign `jobs.status` directly -- use the state machine.
- Never log or return decrypted secrets.
- All timestamps are timezone-aware UTC.

Run the tests from the repository root: `pytest shared/tests`.
