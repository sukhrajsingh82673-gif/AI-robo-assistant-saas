# Database Restore Runbook

## Purpose
Restore the authoritative PostgreSQL 16 cluster from a verified PITR or logical backup without crossing tenant boundaries.

## Preconditions
- Incident commander and data owner are present.
- The target restore timestamp is recorded in UTC.
- The affected tenant/company scope is known.
- Writes are paused or the application is in maintenance mode.

## Restore
1. Snapshot the current cluster before any destructive action.
2. Provision a new PostgreSQL 16 instance; never restore over the live primary.
3. Restore the base backup, then replay WAL to the approved timestamp.
4. Apply additive migrations only after the restore reaches a consistent state.
5. Run RLS policy checks and tenant-boundary probes before switching traffic.

## Verification
- `pg_isready`, replication status, and migration ledger are clean.
- Row counts and checksums match the approved recovery point.
- Cross-tenant SELECT probes return zero rows.
- Application `/readyz` and a read-only smoke mission pass.

## Rollback
Keep the original primary available. If verification fails, repoint the application to the original primary and reopen writes only after the incident commander signs off.

## Evidence
Attach restore logs, target timestamp, checksums, RLS probe output, operator name, and duration to `docs/operations/evidence/`.
