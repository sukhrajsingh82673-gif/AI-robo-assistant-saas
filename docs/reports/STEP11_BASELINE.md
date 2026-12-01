# ZONATA Step 11 Phase 0 Baseline Report

**Branch:** `step11-operational-autonomy` (branched from `main` at `1e07817`)  
**Inspected:** `2026-12-01`  
**Execution Environment (Local):** Android/ARM64 Termux, Python `3.14.10`, Pydantic `1.10.27` (Docker daemon unavailable locally; multi-image builds gated on `.github/workflows/ci-step11.yml`).

---

## 1. Re-Verification of Prompt Starting Facts (F1–F15)

| # | Prompt Claim | Re-Verification on `main` (`1e07817`) | Verdict |
|---|---|---|---|
| **F1** | `step1`–`step10` merged; `agent-factory/implementation` has 1 unmerged commit. | `step4`–`step10` have `0` commits ahead of `main`. Remote `origin/agent-factory/implementation` (`1269a26d`, Merge PR #19 `6ae44f6` + `710cca0`) has git tree `c2cfafda6af7caf0e543313bbc7fd0a0e68b4e6e` **identical** to `710cca0` (already an ancestor of `main`). Historical local `step1` (ahead 1), `step2` (ahead 4), `step3` (ahead 6) hold pre-Step10 commits; critical Step 2/3 fixes were ported via `fix-001..007`. | **Verified (`1269a26d` adds 0 unique files -> recommend DROP)** |
| **F2** | `render.yaml` deploys `ui-redesign` (`186` behind `main`, `0` ahead). | `render.yaml:14` declares `branch: ui-redesign`. `git rev-list --left-right --count origin/ui-redesign...main` (`fa6ffcb...1e07817`) returns `0	186`. | **Confirmed exact (`0` ahead, `186` behind)** |
| **F3** | Gate is `NOT_READY`; 63 blockers; gap register lists 132 open (57 blocking); 7 unsigned fixes; no 7-day soak. | `docs/reports/LAUNCH_READINESS_REPORT.md` shows `NOT_READY`, 63 blockers across 10C/10D/10E/10F/10B-FIX, `fix-001..007` unsigned, `0s observed` soak; `docs/reports/GAP_REGISTER.md` lists `132` (`57` launch-blocking, `75` non-blocking). | **Confirmed exact** |
| **F4** | Live Agent Factory router wires fake ports; `AF_ENABLED` defaults on. | `agent_factory/api/routes.py:43,46-47,63-65` wires `FakeApprovalPort`, `FakeRuntimePort`, `FakeWorkforcePort`, and defaults `AF_ENABLED` to `"1"`. | **Confirmed exact** |
| **F5** | LangGraph/ADK/Temporal/Playwright/MCP not in `requirements.txt` or `Dockerfile`. | None of `langgraph`, `google.adk`, `temporalio`, `playwright`, `mcp` are in `requirements.txt` or installed in Python runtime; `Dockerfile:23` installs only `requirements.txt`. Phase 0 adds hash-locked `requirements/{core,agents,durable,browser,connectors}.txt` + separate worker Dockerfiles. | **Confirmed; worker groups & images added** |
| **F6** | `requirements.txt` pins Pydantic `1.10.27`; `core/departments/schema.py` uses `regex=`. | `requirements.txt:415` pins `pydantic==1.10.27`. Scan found 6 protected files with v1-only calls (`core/departments/schema.py`, `core/llm/typed_output.py`, `core/ports/llm.py`, `core/tools/contract.py`, `core/tools/registry.py`, `core/agents/runtime.py`). Dual-compat migration filed under `fix-008`. | **Confirmed; `fix-008` filed for owner signature** |
| **F7** | `core/ports/browser.py` has navigate/click/fill, no submit or upload. | `BrowserActionType` (`core/ports/browser.py:36-45`) enumerates `GOTO, CLICK, FILL, SELECT_OPTION, PRESS, EVALUATE, SCREENSHOT, CONTENT, DOWNLOAD`; no `SUBMIT` or `UPLOAD`. | **Confirmed exact** |
| **F8** | Default LLM provider `embedded_free` uses Ollama or keyless Pollinations egress. | `core/llm_runtime.py:8-14,49-50` defaults to `embedded_free` -> `https://text.pollinations.ai/openai` (`openai-fast`) when Ollama is unreachable. | **Confirmed exact** |
| **F9** | Model tiers hardcode legacy model IDs; multiple routers coexist. | `core/ports/llm.py:96-100` hardcodes `claude-3-7-sonnet`, `claude-3-5-sonnet`, `claude-3-5-haiku`; 6 modules coexist (`cognitive_model_provider.py`, `cognitive_model_router.py`, `model_data_firewall.py`, `model_gateway.py`, `model_gateway_v4.py`, `model_router_v6.py`). | **Confirmed exact** |
| **F10** | Web sign-out clears browser `localStorage` only; never calls `/api/auth/revoke`. | `web/app.js:346-351,1104-1106` & `web/ura_shell.js:526-530` clear `localStorage` keys only and never invoke `/api/auth/revoke`. | **Confirmed exact** |
| **F11** | `/api/auth/revoke` lacks token ownership checks. | `api_server.py:4611-4632` passes any authenticated caller's `token`/`token_id` directly to `TokenRevocationStore.revoke(tok_id)` without checking owner or tenant. | **Confirmed exact** |
| **F12** | No password-reset or email-verification route. | Route scan of `api_server.py` confirms no password-reset or email-verification endpoints. | **Confirmed exact** |
| **F13** | Registration hardcodes `US`/`$`/`UTC`/one industry, caps pilot at 3, leaks raw exceptions. | `api_server.py:4500-4514,4568,4607` hardcodes `'US'`, `'Enterprise Cloud & SaaS'`, `'$'`, `'UTC'`, caps `MAX_DESIGN_PARTNER_ORGS` at `3` under default pilot mode, and returns `str(e)` in HTTP 500 JSON. | **Confirmed exact** |
| **F14** | Departments still use in-memory, fallback, or simulated transports. | `docs/reports/DEPARTMENT_CAPABILITY_STATUS.md` and `docs/reports/GAP_REGISTER.md` show `PARTIAL`/`SANDBOX`/`native_fallback`/in-memory stores across FIN, SALES, SUPPORT, LEGAL, etc. | **Confirmed exact** |
| **F15** | Repo is public, has no project `LICENSE` file, and `main` lacks branch protection. | `gh repo view` reports `isPrivate: false`; `gh api .../branches/main/protection` returns HTTP 404 (`Branch not protected`); no root `LICENSE` file exists (`THIRD_PARTY_LICENSES.md` exists). | **Confirmed exact** |

---

## 2. Capability & Readiness Table

Allowed status labels strictly follow Step 11 Phase 0.1 (`LIVE_VERIFIED`, `PARTIAL`, `SANDBOX`, `NOT_CONFIGURED`, `NOT_IMPLEMENTED`, `BROKEN`).

| Capability | Status | Observed Evidence | Next Phase Action |
|---|---|---|---|
| Governance Kernel (Constitution, Policy, Gateway, Approvals, Evidence) | `LIVE_VERIFIED` | Verified locally across 2,866 baseline tests + SQLite backup/restore drill (`10/10` docs SHA-256, `3/3` Merkle roots, `50/50` journal entries). Live PG16 RLS in CI. | Preserve across Phases 1–7 (`fix-<id>` only) |
| Preservation & Rule 85 Fix Lane | `PARTIAL` | Preservation engine passes on `main` (`fix-001..009` structurally valid); strict signature check returns FAIL (`EXIT 1`) awaiting OpenCode + Owner signatures. | Owner signs `fix-001..009` |
| Auth, Sessions, Password Reset & Email Verification | `BROKEN` | `/api/auth/revoke` lacks ownership/tenant check (F11); browser sign-out leaves server token live (F10); no password reset / email verify (F12); raw exception leak (F13). | Phase 1 |
| Model Gateway & Routing Consolidation | `SANDBOX` | Legacy model IDs hardcoded (`claude-3-7-sonnet`); 6 separate router modules; default `embedded_free` Pollinations egress (F8/F9). | Phase 2 |
| Agent Runtime Frameworks (LangGraph, Google ADK, Temporal, MCP) | `NOT_IMPLEMENTED` | Adapter scaffolds exist; runtime packages pinned/hash-locked in `requirements/{agents,durable,connectors}.txt` + `Dockerfile.agent-worker`; live worker execution & image builds unexecuted locally (Termux). | Phase 0 CI + Phase 2 |
| Agent Factory Live Provisioning | `BROKEN` | `agent_factory/api/routes.py` wires `FakeApprovalPort`, `FakeRuntimePort`, `FakeWorkforcePort`. | Phase 2 |
| Browser Worker (Playwright + Submit/Upload) | `NOT_IMPLEMENTED` | `core/ports/browser.py` lacks `SUBMIT`/`UPLOAD`; `playwright==1.65.2` hash-locked in `requirements/browser.txt` + `Dockerfile.browser-worker` pending CI build. | Phase 0 CI + Phase 3 |
| Department Execution & Connectors (Sales, Support, Finance, HR, Legal, etc.) | `PARTIAL` | Process packs & schemas present; department transports run in-memory/sandbox/fallback (`DEPARTMENT_CAPABILITY_STATUS.md`). | Phase 4–5 |
| Telemetry & Alerting Probes (OpenTelemetry / Prometheus) | `NOT_CONFIGURED` | Metrics exposition exists locally; external OTEL collector & live staging alerts `otel_verified: false`. | Phase 5 / 7 |
| Staging Render Blueprint (`render.yaml`) | `BROKEN` | Points at stale `ui-redesign` (`186` commits behind `main`). `scripts/check_deploy_drift.py` fails intentionally until owner approves switch. | Phase 0 Owner Decision |
| Hosted Multi-Day Soak & External Audits | `NOT_CONFIGURED` | Hosted `N>=7` day soak (`0s` observed) and all 12 external audit/human evidence items (`EV-01..12`) are unsupplied. | Phase 7 |

---

## 3. Baseline Test Run (`main` at `1e07817`, Python `3.14.10`, Pydantic `1.10.27`)

- Full repository pytest (`ZONATA_TEST_MODE=1 ZONATA_DB_DIALECT=sqlite python3 -m pytest tests/ -q`):
  **`2,866 passed, 32 skipped, 0 failed`** (`8 subtests passed`, `6 warnings` in `1176.43s`).
- `tests/test_step7b_platform.py`: **`passed`** cleanly under `pydantic==1.10.27`.
- Backup & restore drill (`scripts/backup_restore_drill.py` on isolated SQLite DB): **`[BACKUP_RESTORE_DRILL_VERIFIED]`** (`10/10` docs SHA-256 parity, `3/3` Merkle roots, `50/50` balanced entries). Live PostgreSQL 16 / Neon backup & restore remains `UNVERIFIED_ON_REAL_HOST` without a live PG/Neon target.

---

## 4. `render.yaml` Proposed Switch & Unmerged Branch Recommendation

1. **`render.yaml` Proposal (Not Yet Applied — Awaiting Owner Approval + Live Neon DB Backup Verification):**
   ```diff
   --- a/render.yaml
   +++ b/render.yaml
   @@ -11,7 +11,7 @@ services:
        dockerfilePath: ./Dockerfile
        plan: free
        region: oregon
   -    branch: ui-redesign
   +    branch: main
        healthCheckPath: /readyz
   ```
2. **`origin/agent-factory/implementation` (`1269a26d`) Verdict: `DROP`:**
   Commit `1269a26d` merges `6ae44f6` (already ancestor of `main`) with `710cca0` (already ancestor of `main`), producing tree SHA `c2cfafda6af7caf0e543313bbc7fd0a0e68b4e6e`, which is byte-identical to `710cca0`. It adds **0** new files or commits relative to `main`.
