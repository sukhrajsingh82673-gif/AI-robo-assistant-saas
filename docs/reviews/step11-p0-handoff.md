# OpenCode Supervisor Handoff — Step 11 Phase 0 (Baseline, Dependencies & Deployment)

- **Role:** Antigravity (BUILDER)
- **Branch:** `step11-operational-autonomy` (branched from `main` at `1e07817`)
- **Date:** `2026-12-01`
- **Status:** Phase 0 build complete locally; external OpenCode Supervisor review (`docs/reviews/step11-p0-review.md`), CI container image builds (`ci-step11.yml`), and Owner signatures on `fix-001`–`fix-009` + `render.yaml` remain pending.

---

## 1. Preservation Result

- **Steps 1–5 (`PreservationEngine` + `tests/test_step6_preservation_contract.py`):** **PASS** (after cascading `fix-008` and `fix-009` hashes via `scripts/reseal_baselines_for_fix_lane.py`).
- **Steps 6–9 (`tests/test_preservation_step7.py`, `test_preservation_step8.py`, `test_preservation_step9.py`):** **PASS**.
- **Step 10 (`tests/test_preservation_step10.py`):** Pre-signoff structural check (`strict_signatures=False`) **PASS**; strict signature check (`strict_signatures=True`) and `scripts/check_fix_lane.py` intentionally return **FAIL / EXIT 1** because `fix-001`–`fix-009` are `PENDING_EXTERNAL_OPENCODE_REVIEW` and `PENDING_OWNER_SIGNATURE`.
- **Rule 25 & Rule 34 linters:** `[PASS]` zero violations.

---

## 2. What Changed & What Is Live vs Sandbox / Missing

### Files Added / Changed
- **Baseline Verification & Report (F1–F15):** [`docs/reports/STEP11_BASELINE.md`](../reports/STEP11_BASELINE.md)
- **Rule 85 Fix Requests (Protected Files):**
  - [`security/fix_requests/fix-008.md`](../../security/fix_requests/fix-008.md): Mechanical Pydantic 1+2 dual-compatibility edits across `core/departments/schema.py`, `core/llm/typed_output.py`, `core/ports/llm.py`, `core/tools/contract.py`, `core/tools/registry.py`, and `core/agents/runtime.py` (`62` numstat lines). Root `requirements.txt` stays at `pydantic==1.10.27` awaiting owner signature.
  - [`security/fix_requests/fix-009.md`](../../security/fix_requests/fix-009.md): Updated [`THIRD_PARTY_LICENSES.md`](../../THIRD_PARTY_LICENSES.md) (`+25` lines) with verified PyPI versions and non-copyleft SPDX licenses for Step 11 worker dependency groups.
- **Hash-Locked Dependency Groups (`requirements/`):**
  - [`requirements/core.txt`](../../requirements/core.txt) (copy of lean `requirements.txt` for web API)
  - [`requirements/core-pydantic2.txt`](../../requirements/core-pydantic2.txt) (18 packages, `pydantic==2.14.4`)
  - [`requirements/agents.txt`](../../requirements/agents.txt) (66 packages: `pydantic==2.14.4`, `langgraph==1.2.24`, `google-adk==2.15.1`)
  - [`requirements/durable.txt`](../../requirements/durable.txt) (9 packages: `temporalio==1.37.0`, `pydantic==2.14.4`)
  - [`requirements/browser.txt`](../../requirements/browser.txt) (2 packages: `playwright==1.65.2`, `greenlet`)
  - [`requirements/connectors.txt`](../../requirements/connectors.txt) (28 packages: `mcp==2.3.0`, `pydantic==2.14.4`)
  - Cross-group version alignment verified across all 85 unique packages (`0` conflicts, `0` copyleft/missing licenses).
- **Separate Worker Images & CI Pipeline:**
  - [`docker/Dockerfile.agent-worker`](../../docker/Dockerfile.agent-worker), [`docker/Dockerfile.browser-worker`](../../docker/Dockerfile.browser-worker), leaving [`docker/Dockerfile.api`](../../docker/Dockerfile.api) / [`Dockerfile`](../../Dockerfile) lean.
  - [`.github/workflows/ci-step11.yml`](../../.github/workflows/ci-step11.yml): builds all 3 images, runs inside-container Python import smoke checks (`pydantic`, `langgraph`, `google.adk`, `temporalio`, `mcp`, `playwright`), executes Python 3.12 Pydantic 2 tests, and enforces the deploy-branch drift gate.
- **Deployment Truth & Drift Gate:**
  - [`scripts/check_deploy_drift.py`](../../scripts/check_deploy_drift.py): checks `render.yaml` deploy branch against `main`; exits `1` when behind (`ui-redesign` is `0` ahead, `186` behind `main`).
  - [`render.yaml`](../../render.yaml) left **unmodified** pending Owner approval & live Neon DB backup verification; exact switch diff (`branch: ui-redesign` -> `branch: main`) proposed in `docs/reports/STEP11_BASELINE.md`.
- **Additive Step 11 Preservation Policy & Chained Fix Support:**
  - [`security/protected_paths_step11.yaml`](../../security/protected_paths_step11.yaml), [`core/readiness/fix_lane.py`](../../core/readiness/fix_lane.py), [`core/readiness/preservation.py`](../../core/readiness/preservation.py), [`docs/baselines/STEP1-5..9_BASELINE.json`](../../docs/baselines/STEP1-9_BASELINE.json), [`security/fix_requests/TRACKER.md`](../../security/fix_requests/TRACKER.md), [`docs/reports/GAP_REGISTER.md`](../../docs/reports/GAP_REGISTER.md), [`docs/reports/LAUNCH_READINESS_REPORT.md`](../../docs/reports/LAUNCH_READINESS_REPORT.md).
- **Phase 0 Tests:**
  - [`tests/test_step11_p0_pydantic2.py`](../../tests/test_step11_p0_pydantic2.py)
  - [`tests/test_step11_p0_phase0.py`](../../tests/test_step11_p0_phase0.py)

### Live vs Sandbox / Missing (Honest Status)
- **Live Locally:** Governance kernel tests, SQLite backup & restore drill (`10/10` docs SHA-256, `3/3` Merkle roots, `50/50` balanced entries), deploy-branch drift detection (`0` ahead, `186` behind `main`), PyPI SHA-256 lockfiles.
- **Sandbox / Unverified on Host:** Live Docker image builds (`docker` binary unavailable in Termux ARM64; requires Ubuntu GitHub Actions `ci-step11.yml`), live PostgreSQL 16 / Neon backup & restore, live Playwright Chromium launch, live provider keys, and all external audits (`EV-01..12`) / 7-day soak (`0s` observed).

---

## 3. Commands Run & Test Numbers (Before & After)

- **Baseline before edits (`main` `1e07817`, Python `3.14.10`, Pydantic `1.10.27`, SQLite):**
  - `ZONATA_TEST_MODE=1 ZONATA_DB_DIALECT=sqlite python3 -m pytest tests/ -q` -> **`2,866 passed, 32 skipped, 0 failed`** (`8 subtests passed`, `1176.43s`).
- **Failing-first proof before Phase 0 patches:**
  - `ZONATA_TEST_MODE=1 ZONATA_DB_DIALECT=sqlite python3 -m pytest tests/test_step11_p0_pydantic2.py tests/test_step11_p0_phase0.py -v` -> **`9 failed in 1.07s`**.
- **DB backup & restore drill (`scripts/backup_restore_drill.py` on isolated SQLite DB):**
  - `[BACKUP_RESTORE_DRILL_VERIFIED]` (`10/10` docs SHA-256, `3/3` Merkle roots, `50/50` double-entry parity).
- **Unmerged `origin/agent-factory/implementation` (`1269a26d`) audit:**
  - `git rev-parse 1269a26d^{tree} 710cca0^{tree}` -> identical tree `c2cfafda6af7caf0e543313bbc7fd0a0e68b4e6e`; recommendation: **`DROP`**.
- **Full regression after all code/CI/test edits:**
  - `ZONATA_TEST_MODE=1 ZONATA_DB_DIALECT=sqlite python3 -m pytest tests/ -q` -> **`2,875 passed, 32 skipped, 0 failed`** (`8 subtests passed`, `6 warnings`, `1151.56s`; `2,866` baseline + `9` new Phase 0 acceptance tests).
  - Rule 25 & Rule 34 linters -> **`[PASS]`**.
  - Strict fix-lane gate (`python3 scripts/check_fix_lane.py`) -> **`EXIT 1`** (`9` fix requests structurally valid, `0` strictly signed pending OpenCode + Owner signatures).
  - Deploy-branch drift gate (`python3 scripts/check_deploy_drift.py`) -> **`EXIT 1`** (`ui-redesign` is `0` ahead, `186` behind `main`).
  - Internal `reviewer` subagent audit (`b01d1695-f5e5-4fbb-93c9-5a14c17e52ad`) -> **`PASS`** (all nits addressed; external OpenCode Supervisor review `docs/reviews/step11-p0-review.md` remains pending).

---

## 4. Cost, Rollback & Owner Actions

- **Cost:** `$0` (`requirements/` pinning and CI workflows use open-source OSS packages and existing GitHub Actions setup).
- **Rollback Steps:**
  1. `git checkout main` (leaves `main` untouched at `1e07817`) or `git revert <phase0-commit-sha>` on `step11-operational-autonomy`.
  2. Restore `docs/baselines/STEP1-5..9_BASELINE.json` to `1e07817` (`git checkout 1e07817 -- docs/baselines/ security/ THIRD_PARTY_LICENSES.md core/`).
- **Owner Actions Required:**
  1. Review & sign (or decline) [`security/fix_requests/fix-008.md`](../../security/fix_requests/fix-008.md) and [`security/fix_requests/fix-009.md`](../../security/fix_requests/fix-009.md) alongside existing `fix-001`–`fix-007`.
  2. Verify a live Neon PostgreSQL backup & restore, then approve switching [`render.yaml`](../../render.yaml) line 14 from `branch: ui-redesign` to `branch: main` (which will clear `deploy_branch_drift_gate`).
  3. Confirm dropping stale branch `agent-factory/implementation` (`1269a26d`).
  4. Resolve F15 repository posture: make GitHub repo private or document public exposure acceptance, enable `main` branch protection / secret scanning / push protection, confirm revocation of any previously exposed credentials, and select/commit root `LICENSE` with counsel.
