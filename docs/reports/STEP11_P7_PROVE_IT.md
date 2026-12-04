# Step 11 Phase 7 — Prove It

Status: **HARNESS + ARTIFACTS DELIVERED**. Internal end-to-end proof passes.
External gates (7-day soak, independent pentest, pilot, owner signatures) are
**NOT_RUN/PENDING** and are reported as such — nothing is overclaimed.

## Artifacts

| Artifact | Produced by | Result |
|---|---|---|
| `docs/reports/STEP11_P7_E2E.json` | `scripts/step11_p7_e2e.py` | `PASS` (11/11 internal checks) |
| `docs/reports/STEP11_P7_SOAK.json` | `scripts/step11_p7_soak.py` | `PASS` — `SHORT_SAMPLE`, 2 cycles, 0 errors, `full_7_day_completed=false` |
| `docs/reports/STEP11_P7_LAUNCH_GATE.json` / `.md` | `scripts/step11_p7_launch_report.py` | `NOT_READY`, 86 blockers |

Modules: `core/phase7/e2e.py`, `core/phase7/soak.py`,
`core/phase7/launch_report.py`. Test: `tests/test_step11_p7_prove_it.py`.

## End-to-end proof (internal)

`run_e2e` executes one company end to end and asserts:

- goal → plan → execution `COMPLETED` and variance `MET` (+2,000);
- payment created, duplicate payment `DUPLICATE_BLOCKED`, exactly one payment;
- cockpit cash/profit/forecast = 7,000;
- autonomy promoted to A1 and a mutating action is blocked;
- `EVOLUTION_ENABLED` off by default (proposal suspended);
- launch gate evaluated.

All 11 internal checks pass.

## Launch gate (honest status)

```
10A Cumulative Step 1-9 baseline            PASS
10B Integration environment as code         PASS
10C Lifecycle and 7-day soak                FAIL  (short sample only)
10D External evidence index                 FAIL
10E Operations runbooks and drills          FAIL
10F Pilot readiness                         FAIL
10B-FIX Rule 85 fix lane                    FAIL  (0/19 signed)
=> status NOT_READY, owner_decision_required=true, go_emitted=false
```

## How to run the real gates

```
# Real 7-day soak (run on a long-lived host):
python3 scripts/step11_p7_soak.py --duration-hours 168 --interval-seconds 5

# Re-evaluate the launch gate after external evidence / signatures land:
python3 scripts/step11_p7_launch_report.py
```

## Verification

```
pytest tests/test_step11_p7_prove_it.py   -> 4 passed
```

## External / owner gates (not done here)

- 7-day continuous soak (short sample only in this environment).
- Independent human penetration test.
- Pilot with a real design-partner company and a human go decision.
- Owner signatures for the 19 fix requests (fix lane currently 0 signed).
- `render.yaml` `ui-redesign` → `main` switch and `main` branch protection.
