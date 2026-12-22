#!/usr/bin/env bash
# Restore PostgreSQL and handoff storage into a running Compose stack.
# Usage: ./infra/backups/restore.sh <autoreel.dump> <handoff.tar.gz>
# DESTRUCTIVE: stops the stack, replaces the database and extracts handoff files.
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <autoreel.dump> <handoff.tar.gz>" >&2
  exit 1
fi

cd "$(dirname "$0")/../.."
DUMP="$1"
HANDOFF="$2"

docker compose stop orchestrator orchestrator-worker orchestrator-beat \
  gatherer-api gatherer-worker creator-api creator-worker tester-api tester-worker \
  publisher-api publisher-worker analytics-api analytics-worker dashboard

docker compose exec -T postgres pg_restore -U autoreel -d autoreel --clean --if-exists < "$DUMP"
docker compose exec -T orchestrator tar xzf - -C /app/handoff < "$HANDOFF"

docker compose up -d
echo "Restore complete. Check /readyz and the dashboard before re-enabling live mode."
