# KAIN_S · AutoReel

AutoReel is a coordinated content production system with services for research, creation, review, publishing and analytics. An orchestrator manages job state and a dashboard exposes the workflow.

## Getting started

Install Docker with Compose v2. From the repository root run

```bash
cd autoreel
cp .env.example .env
```

Set the required local secrets in `.env`, then run

```bash
docker compose up --build
```

Open `http://localhost:3000` for the dashboard. Publishing is disabled by default. Configure provider credentials and review the [deployment guide](autoreel/DEPLOY.md) before connecting accounts.

## Documentation

- [AutoReel overview and service map](autoreel/README.md)
- [Deployment](autoreel/DEPLOY.md)
- [Runbook](autoreel/RUNBOOK.md)
- [Architecture decisions](autoreel/DECISIONS.md)

Use licensed media and follow platform rules when publishing. Never commit API keys or browser session data.

## Project information

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

No project license has been specified yet. Check with the maintainers before reusing or distributing the project.
