# Step 12 Phase 3 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-025` (unsigned)

## What changed
- **Owner cockpit API (S3).** Authenticated `GET /api/cockpit` returns the real
  `OwnerCockpit` snapshot (KPIs, risks, decisions, blocked tasks) built from the
  database; `GET /api/cockpit/latest` returns the latest stored snapshot or
  `404 NO_COCKPIT_SNAPSHOT`. Owner/admin/global-admin/executive only.
- **Honest status in the payload.** Each response includes:
  - `live_llm` — read from `docs/reports/LIVE_LLM_PROOF.json`; `UNVERIFIED`
    when absent, never a fabricated `VERIFIED`.
  - `models` — default, canary, model/approved counts from the registry.
- `core/cockpit/status.py` — read-only status helpers (no network, no secrets;
  unknown artifact fields are dropped).

## Commands and real output
```
python3 -m pytest tests/test_step12_p3_cockpit.py -q
→ 6 passed
```

## Deliberately not done (honest)
- **Visual cockpit page:** the API is ready, but the current web shell has no
  cockpit screen and the Step 12 UI-redesign spec (`docs/ui-redesign/SPEC.md`
  + `AGENTS.md`) defines the visual language and acceptance. Adding a page
  without that spec would risk dead controls and failing UI smoke gates, so the
  wiring is left for the UI phase. No fake UI state was added.
- The endpoint builds a snapshot on first `GET /api/cockpit` when none exists;
  subsequent reads use the latest stored snapshot.

## Owner actions
1. Sign or reject `fix-025`.
2. Confirm the cockpit screen should be built under the UI-redesign phase.
