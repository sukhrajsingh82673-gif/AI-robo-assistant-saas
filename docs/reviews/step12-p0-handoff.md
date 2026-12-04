# Step 12 Phase 0 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Status:** COMPLETE for builder deliverables. Owner actions: none.

## What changed
- `docs/reports/STEP12_BASELINE.md` — S1–S12 re-verified; capability snapshot; test evidence.
- Regenerated from code: `security/fix_requests/TRACKER.md` (22), `docs/reports/GAP_REGISTER.md` (148 open / 73 blocking), `docs/reports/CAPABILITY_STATUS.md` (clean-DB probe: 4 OK, 12 SANDBOX, 2 NOT_IMPLEMENTED).
- `security/fix_requests/fix-022.md` — launch-gate retitle + generated-report freshness tooling (script, CI workflow, test).
- `scripts/check_generated_reports_fresh.py` + `.github/workflows/ci-step12.yml`.
- `docs/OWNER_DECISION_LICENSE.md` — licence options only; nothing chosen.

## Commands and real output
```
python3 scripts/check_generated_reports_fresh.py
→ Generated report freshness: PASS (tracker, gap register, capability table)

python3 -m pytest tests/test_step12_p0_reports.py tests/test_preservation_step10.py \
  tests/test_step10a_gap_register.py tests/test_step10b_fix_lane.py -q
→ 16 passed
```
Fix lane: `22/22 structural, 0 signed`.

## Triage
- Full suite (2945 collected) was **not** runnable in one process on the Termux host; delegated to CI. Status `UNVERIFIED`, owner: CI.
- First capability regeneration reported `desktop_control = OK` from a stale local `PAIRED` device row; canonical artifact uses a clean DB (`NOT_IMPLEMENTED`). Probe over-claim logged for Phase 1/5.

## Left for later phases
Pydantic-2 images, deploy branch, cockpit API/UI, scheduler/radar, connectors, signing packet, staging/soak/DR.
