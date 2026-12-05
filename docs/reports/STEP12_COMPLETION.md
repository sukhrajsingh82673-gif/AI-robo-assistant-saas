# Step 12 Completion — Builder Handoff

**Branch:** `step12-launch-completion`  
**Gate verdict:** `NOT_READY` (owner-only blockers remain; no GO is emitted).

## Phases delivered

| Phase | Commit | Delivered |
|---|---|---|
| Phase 0 | `33f82dc` | Honest baseline (`STEP12_BASELINE.md`), regenerated tracker/gap/capability reports, report-freshness CI gate. |
| Phase 1 | `3cec78b` | `render.yaml` → `main`; API/web images use hash-locked `core-pydantic2.txt`; `/readyz` reports agent/browser/embedded workers. |
| Phase 2 | `556353a` | Single model registry + aliases; authenticated `GET /api/models`; live LLM probe (`VERIFIED`/`UNVERIFIED`/`FAILED`) and proof artifact. |
| Phase 3 | `95cdfef` | Authenticated `GET /api/cockpit` and `/api/cockpit/latest` with honest live-LLM/model status. |
| Phase 4 | `d8146e1` | `GET /api/scheduler/status` (honest `NOT_ENABLED` unless enabled) and `GET /api/connectors/status` (`NOT_CONFIGURED` with missing prerequisites). |
| Phase 5 | `32cc154` | `GET /api/pilot/readiness` (cap default 3, SMTP, Google OAuth, browser) and re-verified pilot/auth/browser paths. |
| Phase 6 | this commit | `GET /api/launch-gate` (reads the real gate artifact) and this completion report. |

## New authenticated endpoints
- `GET /api/models`
- `GET /api/cockpit`, `GET /api/cockpit/latest`
- `GET /api/scheduler/status`
- `GET /api/connectors/status`
- `GET /api/pilot/readiness`
- `GET /api/launch-gate`

All require an authenticated owner/admin/global-admin/executive where noted, and
never return credentials.

## Verification (local, Termux)
- Preservation, gap register, fix lane, launch gate: pass.
- Fix lane: 27 fix requests, structural 27/27, 0 signed.
- Report freshness: pass.
- Phase test suites: Phase 0–6 tests pass (see each handoff).

## Honestly unverified here (CI/owner-authoritative)
- Full single-process suite (2945 collected) — OOM on this host; CI is the source of truth.
- Docker image builds and in-image imports — no Docker here.
- Pydantic 2 runtime — local runtime is 1.10.27; CI `core-pydantic2` group is authoritative.
- Live LLM call — no provider key; artifact is `UNVERIFIED`.
- Staging end-to-end, 7-day soak, DR-01..06, external audits EV-01..12.

## Owner-only actions (why the gate is NOT_READY)
1. Sign or reject the 27 fix requests (0 signed).
2. Choose the licence (`docs/OWNER_DECISION_LICENSE.md`); no licence is selected.
3. Approve the deploy branch and provide database backup/restore proof.
4. Supply provider, SMTP, Google OAuth, and vendor keys.
5. Run the 7-day soak and staging e2e; complete DR-01..06 and external audits.
6. Decide on pilot expansion beyond 3 and any paid plan.

No `git push` was performed during Step 12; the owner pushes and GitHub Actions
is the source of truth.
