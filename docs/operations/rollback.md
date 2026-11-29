# Release Rollback Runbook

## Purpose
Return to the last verified release when a canary or production signal fails.

## Triggers
- Error budget burn, failed smoke mission, data-integrity alert, or security regression.
- The release owner or incident commander declares rollback.

## Pre-checks
- Confirm the previous image digest and migration compatibility.
- Confirm no irreversible migration has run without a tested down path.
- Freeze new deploys and record the current release digest.

## Rollback
1. Shift traffic to the previous verified image digest.
2. Stop new work and drain queues using `queue_drain.md`.
3. Revert configuration and feature flags to the last verified snapshot.
4. Run forward-compatible migrations only; never run an untested down migration.
5. Verify the previous release with the production smoke suite.

## Verification
- `/readyz`, synthetic mission, ledger reconciliation, and tenant-boundary probes pass.
- Error rate and latency return to the pre-release baseline.
- Status page and internal incident record reflect the rollback.

## Evidence
Attach image digests, rollout history, smoke output, migration decision, and operator/timestamp.
