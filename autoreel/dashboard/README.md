# Dashboard

Next.js (App Router) + TypeScript + Tailwind. P1 ships the login page and the
live pipeline overview; the remaining pages (`/channels`, `/accounts`,
`/api-keys`, `/queue`, `/review`, `/library`, `/analytics`, `/costs`, `/logs`,
`/settings`) arrive with their backend phases.

> Next.js 16.5.1 is used instead of the originally specified 14.x because the 14
> line has unpatched critical security advisories. See `DECISIONS.md` D-011.

## Run

```bash
npm install
cp .env.local.example .env.local   # point NEXT_PUBLIC_API_URL at the API
npm run dev                       # http://localhost:3000
```

The orchestrator must be running and seeded; sign in with the
`SEED_OWNER_EMAIL` / `SEED_OWNER_PASSWORD` from `.env`.

## Auth (P1)

The JWT is stored in `localStorage` (`autoreel.token`) and attached as a bearer
header. This is acceptable for the P1 shell; an httpOnly cookie with CSRF
protection replaces it before production (tracked in `DECISIONS.md` D-006).
