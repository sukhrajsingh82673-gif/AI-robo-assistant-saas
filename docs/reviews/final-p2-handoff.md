# Final Phase 2 — Handoff

**Branch:** `final-operational`  
**Fixes:** `fix-039` (unsigned)

## Delivered
- `/internal/tick` (GET and POST) run one durable `AutonomousDaemon.tick()`
  behind `INTERNAL_TICK_TOKEN`.
- `.github/workflows/zonata-tick.yml` drives the tick every 5 minutes.
- `core/free_tier_guard.py` with `free`/`paid` profiles, limits exposed on
  `/readyz`, and `enforce()` for future call sites.
- `MOVE_TO_PAID.md` upgrade/backup/rollback runbook for the owner.
- `docs/reports/FINAL_P2_FREE_STACK.md` records the evidence.

## Failing first → passing
Baseline lacked the endpoint: `3 passed, 4 failed`. After: `7 passed`.

## Owner actions / open
- Set `ZONATA_STAGING_URL` and `INTERNAL_TICK_TOKEN` in GitHub secrets, then let
  the workflow fire and confirm a 200 in the Actions log.
- Confirm Render sleep/wake and Neon quotas on the real stack.
- Decide when to run `MOVE_TO_PAID.md`.

## Rollback
Revert this commit. `/internal/tick` disappears; no schema or data migration is
involved.
