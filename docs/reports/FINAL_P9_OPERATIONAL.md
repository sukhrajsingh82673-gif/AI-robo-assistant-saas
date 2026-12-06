# Final Phase 9 — Operational readiness

**Status:** local evidence complete; launch gate stays **NOT_READY** and no GO is
emitted. The remaining items need the hosted stack and the owner.

## Verified locally
- Step 12 acceptance and gate suites: `34 passed`
  (`test_step12_p0_reports.py` … `test_step12_p7_prove_it.py`).
- Real-server smoke on a clean SQLite database: 9/9 checks PASS (register, login,
  token, old token refused, skills, MCP servers, companies, logout, readyz).
- `python3 scripts/step12_prove_it.py`: **PASS / NOT_READY / go_emitted=false**;
  `artifacts/step12_prove_it.json` is deterministic (no timestamp).
- `docs/reports/STEP11_P7_SOAK.json`: 2 cycles, 0 errors, `full_7_day_completed=false`
  — reported honestly, not as a soak pass.

## Still blocking READY (owner / hosted)
1. Deploy `final-operational` to Render + Neon (owner pushes; agent may not).
2. Run the full operational scenario against the real staging URL (not localhost).
3. Complete a 24-hour soak and a 7-day soak with zero unexplained errors.
4. Execute DR-01…06 on the hosted stack, including a real restore drill and the
   recorded RPO/RTO. Existing `V3_DR_RESULTS.md`/`V4_DR_VALIDATION.md`/
   `V5_DR_RESULTS.md` are historical, not a fresh drill.
5. Independent security review sign-off; confirm no high/critical finding.
6. Owner signs fix-001…fix-044 (currently **0 signed**); unsigned fixes keep the
   gate closed.
7. Provider keys, SMTP/OAuth, backups/PITR and the paid-plan decision
   (`MOVE_TO_PAID.md`) recorded in the owner packet.
8. Owner runs the gate and decides GO/NO-GO. The agent never emits GO.

## Owner packet
- Branch: `final-operational` (local, not pushed by the agent).
- Fixes: `security/fix_requests/fix-001…044.md`, `TRACKER.md`.
- Evidence: `docs/reports/FINAL_P0…P9*`, `artifacts/step12_prove_it.{json,md}`,
  `docs/reports/STEP11_P7_LAUNCH_GATE.json`, smoke output.
- Incident/rollback: per-phase handoffs (`docs/reviews/final-p*-handoff.md`) and
  `MOVE_TO_PAID.md`.
