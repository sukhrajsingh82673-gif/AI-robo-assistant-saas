# Backup and Restore Drill

## Scope
Exercise PostgreSQL PITR, object-store version recovery, KMS key availability, and tenant-scoped export/restore in an isolated environment.

## Restore
1. Provision an isolated PostgreSQL 16 target and object-store bucket.
2. Restore the latest base backup and replay WAL to a recorded timestamp.
3. Restore a sampled tenant export and verify its manifest hash.
4. Confirm the restore target has no route to production.

## Verification
- RLS probes return zero cross-tenant rows.
- Sampled documents match SHA-256 manifests.
- Ledger totals reconcile with the backup manifest.
- Restore duration is recorded against the RTO.

## Timing
Record start, base-restore complete, WAL replay complete, verification complete, and total elapsed time.

## Evidence
Attach the restore log, target timestamp, checksums, RLS output, timing, operator, and reviewer.
