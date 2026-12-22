# Infrastructure

- `migrations/` -- Alembic migrations for the shared PostgreSQL schema.
- `nginx/` -- reverse proxy config (production, P10).
- `backups/` -- database/object-storage backup scripts (P10).

## Migrations

Run from the repository root:

```bash
alembic -c infra/migrations/alembic.ini upgrade head
alembic -c infra/migrations/alembic.ini revision --autogenerate -m "describe change"
```

The URL comes from `DATABASE_URL` (via `shared.config.Settings`). The
orchestrator container applies migrations on startup.
