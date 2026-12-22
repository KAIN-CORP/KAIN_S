#!/usr/bin/env bash
# Back up PostgreSQL and the handoff volume from a running Compose stack.
# Usage: ./infra/backups/backup.sh   (BACKUP_DIR overrides the destination)
set -euo pipefail

cd "$(dirname "$0")/../.."

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"

docker compose exec -T postgres pg_dump -U autoreel -d autoreel -Fc \
  > "$BACKUP_DIR/autoreel-$STAMP.dump"
docker compose exec -T orchestrator tar czf - -C /app/handoff . \
  > "$BACKUP_DIR/handoff-$STAMP.tar.gz"

# Keep 14 days locally; copy off-box for real disaster recovery.
find "$BACKUP_DIR" -type f -mtime +14 -delete

printf 'Backup complete: %s/autoreel-%s.dump and %s/handoff-%s.tar.gz\n' \
  "$BACKUP_DIR" "$STAMP" "$BACKUP_DIR" "$STAMP"
