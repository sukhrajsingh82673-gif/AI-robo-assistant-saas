# Step 12 Phase 4 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-026` (unsigned)

## What changed
- **Scheduler truth (S4).** `core/baseline/scheduler.py` gains read-only
  `scheduler_status()`: `state` is `NOT_ENABLED` unless
  `ZONATA_SCHEDULER_ENABLED=1`, with real job counts, due-now count, last run,
  and the leader lease. Authenticated `GET /api/scheduler/status`
  (owner/admin/global-admin/executive).
- **Connector truth (S7).** Authenticated `GET /api/connectors/status` lists
  the real adapters and probes each one. A connector without its prerequisites
  reports `NOT_CONFIGURED` with the missing env-var names; it never reports
  connected or returns fixture data.

## Commands and real output
```
python3 -m pytest tests/test_step12_p4_scheduler_connectors.py -q
→ 5 passed

python3 -m pytest tests/test_always_on_baseline.py \
  tests/test_step11_p4_skills_connectors_a2a.py \
  tests/test_v6_workforce_scale_and_scheduler.py -q
→ 17 passed
```

## Honest limits
- The server still does **not** auto-start a scheduler loop; the endpoint says
  `NOT_ENABLED` until a worker/deploy sets `ZONATA_SCHEDULER_ENABLED=1`. This is
  intentional, not a fake "running" state.
- Connectors are truthfully `NOT_CONFIGURED` without provider credentials
  (owner-only secrets). No synthetic data is returned.

## Owner actions
1. Sign or reject `fix-026`.
2. Decide whether the scheduler runs embedded (`ZONATA_SCHEDULER_ENABLED=1`) or
   as a separate worker, and supply connector credentials when ready.
