# Step 12 Phase 7 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-029` (unsigned)

## What changed
- **One prove-it gate.** `scripts/step12_prove_it.py` runs report freshness,
  deploy drift, and the Phase 0–6 + preservation/fix-lane/launch-gate tests,
  then writes `artifacts/step12_prove_it.json` and `.md`.
- **CI.** `.github/workflows/ci-step12.yml` job `phase7-prove-it` runs the
  script and uploads the JSON artifact.
- The proof never emits a GO: it records the real gate verdict
  (`NOT_READY`) and fails if any builder gate fails.

## Commands and real output
```
python3 scripts/step12_prove_it.py
→ {"status": "PASS", "launch_verdict": "NOT_READY", "go_emitted": false,
   "checks": {"deploy_drift": true, "gate_tests": true, "report_freshness": true}}
```

## What "PASS" means here
All builder-owned gates pass. It does **not** mean launch-ready: the gate stays
`NOT_READY` until owner/external blockers (signing, licence, deploy approval,
credentials, soak, DR, audits) are cleared.

## Owner actions
1. Sign or reject `fix-029` (and the other 28 requests).
2. Push the branch; GitHub Actions is the authoritative run.
3. Clear the owner-only blockers listed in `STEP12_COMPLETION.md`.
