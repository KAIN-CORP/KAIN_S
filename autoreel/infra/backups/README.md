# Backups

`backup.sh` dumps PostgreSQL (custom format) and archives the handoff volume
through the running orchestrator container. `restore.sh` is destructive: it
stops the stack, restores both, and starts it again.

```bash
./infra/backups/backup.sh
# cron (daily at 03:15 UTC):
# 15 3 * * * cd /opt/autoreel && ./infra/backups/backup.sh >> /var/log/autoreel-backup.log 2>&1
```

Copy backups off the host (S3/R2, another disk) -- a backup on the same disk is
not disaster recovery.

## Restore drill

1. Take a fresh backup first.
2. `./infra/backups/restore.sh backups/autoreel-<stamp>.dump backups/handoff-<stamp>.tar.gz`
3. Verify `/readyz`, log in, check a job's audit trail.
4. Keep `PUBLISHER_LIVE_MODE=false` until a human has checked the pipeline; a
   restored database may still have jobs in `PUBLISHING`.

If using S3-compatible storage instead of the handoff volume, back up the bucket
with your provider's tooling (e.g. `rclone sync`) and only restore PostgreSQL.
