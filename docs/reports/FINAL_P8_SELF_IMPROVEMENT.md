# Final Phase 8 — Self-improvement loop

**Status:** IMPLEMENTED for one governed run per day; failure collection is still
the caller's job.

## Existing, verified here
`core/evolution/loop.py` (`SelfImprovementLoop.tick`) already:
- turns a seeded failure into a proposal only through the governed release
  manager (never a hot edit);
- refuses evaluation, gate, authority and readiness/launch-gate targets;
- keeps `EVOLUTION_ENABLED` off by default;
- never activates a release (dual human control only);
- has regression auto-rollback in the pipeline and mandatory rollback actions.

`tests/test_step11_p6_self_improvement.py` — 7 passed with the control test.

## Added
`core/evolution/daily.py` — `DailySelfImprovement.run(failures, company_id)`:
- one row per UTC day in `evolution_daily_runs`; a second call the same day
  returns `ALREADY_RUN` and does no work;
- delegates to the existing loop, so protected targets stay refused and nothing
  is activated;
- records proposed/refused counts for the owner.

## Verified
`tests/test_final_p8_daily.py`: 3 passed. Combined regression: 7 passed before,
10 passed after.

## Open / not claimed
Automatic failure ingestion and a cron entry for the daily run; PR creation to a
remote is owner/CI work. No self-edit is performed locally.
