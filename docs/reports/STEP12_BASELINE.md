# STEP12 Baseline — Honest Starting Point

**Date:** 2026-12-04  
**Branch:** `step12-launch-completion` (from `main` @ `15e9ddf`)  
**Role for this build:** Builder (owner instruction). Independent review remains a separate actor.

## 1. Starting facts re-verified (S1–S12)

| # | Fact | Re-checked | Evidence |
|---|---|---|---|
| S1 | `render.yaml` deploys `ui-redesign` | CONFIRMED | `render.yaml:14` `branch: ui-redesign` |
| S2 | Web images install only `requirements.txt` (`pydantic==1.10.27`); Pydantic-2 groups exist; code still uses `regex=` | CONFIRMED | `Dockerfile:22-23`, `docker/Dockerfile.api:22-23`, `docker/Dockerfile.agent-worker:19-28`, `requirements/*` |
| S3 | Cockpit/goals/autonomy exist in code, no `/api/owner/*` routes or web screen; P7 90-day run is simulated | CONFIRMED | `api_server.py` has no `/api/owner` matches; `core/cockpit/service.py`, `core/goals/engine.py`, `core/autonomy_ladder.py` |
| S4 | `SelfImprovementLoop` exists; only tests/`core/evolution` reference it; no scheduler | CONFIRMED | 2 references, both in `core/evolution/loop.py` |
| S5 | Model IDs disagree across modules | CONFIRMED | `core/model_catalog.py:22-40`, `core/model_gateway_v4.py:58-63`, `core/ports/llm.py:103-106` |
| S6 | `LLMGateway.generate()` reaches live HTTP outside test mode; no live-key evidence | CONFIRMED | `core/ports/llm.py`; gap `capability:llm = SANDBOX` |
| S7 | Connectors run on fixtures; departments/capabilities not live | CONFIRMED | `GAP_REGISTER.md` (see §3) |
| S8 | Fix tracker stale (17) vs files on disk | CONFIRMED then FIXED | 22 `fix-*.md`; tracker regenerated to 22 |
| S9 | Launch gate `NOT_READY`; soak 0s; EV/DR/pilot incomplete | CONFIRMED | `STEP11_P7_LAUNCH_GATE.json` |
| S10 | Full suite not confirmed green on pinned versions | CONFIRMED / UNVERIFIED | collection = 2945 tests; full single-process run not possible on this Termux host (memory); delegated to CI |
| S11 | Stale/mislabelled docs; no `LICENSE`; public repo | CONFIRMED then PART-FIXED | gate retitled via `fix-022`; `docs/OWNER_DECISION_LICENSE.md` added; `LICENSE` still absent by design |
| S12 | Pilot cap 3; SMTP/OAuth unconfigured; browser `NOT_IMPLEMENTED` | CONFIRMED | `api_server.py:1166,1194,4909`; capability table |

## 2. Capability truth snapshot (clean-DB probe)

Regenerated with `scripts/reality_probe.py` against a **clean** SQLite DB:

```bash
ZONATA_DB_PATH="$HOME/.cache/zonata/step12_clean.db" ZONATA_DB_DIALECT=sqlite \
  ZONATA_TEST_MODE=1 python3 scripts/reality_probe.py --out docs/reports/CAPABILITY_STATUS.md
```

| Status | Count | Capabilities |
|---|---|---|
| `OK` / live in this environment | 4 | `database`, `observability`, `secrets`, `workflow_engine` |
| `SANDBOX` | 12 | `antivirus`, `calendar`, `email_in`, `email_out`, `key_management`, `llm`, `mcp`, `ocr`, `payments`, `search`, `storage`, `text_extraction` |
| `NOT_IMPLEMENTED` | 2 | `browser`, `desktop_control` |
| `NOT_CONFIGURED` / `UNVERIFIED_ON_REAL_HOST` / `FAILED` | 0 | — |

**Triage note (real defect, environment-triggered):** a first regeneration on the
developer host reported `desktop_control = OK` because a stale `PAIRED` row existed
in the local `storage/` DB. The probe checks `pairing_status='PAIRED'` but not live
connectivity. The canonical artifact now uses a clean DB (→ `NOT_IMPLEMENTED`).
The probe's stale-row over-claim is recorded as a Phase-1/5 follow-up (owner:
builder) and must not be treated as live.

## 3. Test evidence (this tree)

| Suite | Result |
|---|---|
| Collection | 2945 tests collected |
| Step 11 P0–P3 | 24 passed |
| Step 11 P4–P7 + preservation | 23 passed |
| Step 10 guards (incl. fix lane, gap register, launch gate) | 60 passed |
| Model/telemetry/workforce regression (6 files) | 113 passed |
| Phase 0 new tests + preservation + gap + fix lane | 16 passed |
| **Full suite, both Pydantic groups** | **UNVERIFIED** — not runnable in one process on this Termux host; CI (`ci-step11.yml`, new `ci-step12.yml`) is the source of truth |

S10's "6 failures in first 12%" remain **untriaged**; owner: builder; target Phase 1.

## 4. Truth artifacts regenerated

- `security/fix_requests/TRACKER.md` — now lists all **22** requests (structural 22, signed 0). Reconciles the old 17/19/21 mismatch.
- `docs/reports/GAP_REGISTER.md` — regenerated from code: **148** open (`73` launch-blocking, `75` non-blocking).
- `docs/reports/CAPABILITY_STATUS.md` — regenerated from the clean-DB probe.
- `docs/reports/STEP11_P7_LAUNCH_GATE.md/.json` — retitled for Step 12 (`fix-022`); still `NOT_READY`, `go_emitted=false`.
- `docs/OWNER_DECISION_LICENSE.md` — options only; no licence chosen.
- `.github/workflows/ci-step12.yml` — fails on stale generated reports; runs Phase 0/preservation gates.

## 5. Known gaps carried into later phases

- Pydantic 2 migration (Phase 1, fix request required).
- `render.yaml` branch switch + deploy-drift gate (Phase 1).
- Model registry unification + live probe (Phase 2).
- Owner cockpit API/UI and migrations (Phase 3, fix request required for `api_server.py`).
- Autonomous scheduler, radar, real PR wiring (Phase 4).
- Connector/department live-readiness and probes (Phase 5).
- Signing packet, gap breakdown, owner checklist (Phase 6).
- Staging e2e, 24h/7-day soak, DR-01..06, EV pack (Phase 7).

## 6. Owner actions in Phase 0

None. (Licence choice is intentionally deferred to the owner + counsel in
`docs/OWNER_DECISION_LICENSE.md`.)
