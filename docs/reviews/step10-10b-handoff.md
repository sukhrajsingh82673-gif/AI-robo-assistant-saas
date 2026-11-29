# OpenCode Handoff: Sub-Step 10B

## 1. Summary of Changes
- **Integration Environment as Code (`10B.1`):**
  - Added [`docker/docker-compose.integration.yml`](../../docker/docker-compose.integration.yml) covering all core & observability services with pinned tags (zero `:latest`, zero plaintext secrets, parameterized `ZONATA_MODEL_PROVIDER` + `ZONATA_MODEL_MONTHLY_SPEND_CAP_CENTS`, `ZONATA_REGION_CELL=eu-central-1`).
  - Added a one-shot `zonata-migrate` service that applies the base schema and additive migrations with `zonata_migrator` before API/worker startup.
  - Added isolated [`docker/status/docker-compose.status-cell.yml`](../../docker/status/docker-compose.status-cell.yml) on a separate bridge network and volume.
  - Added [`core/readiness/integration_env.py`](../../core/readiness/integration_env.py), [`scripts/integration_bootstrap.py`](../../scripts/integration_bootstrap.py) (seeding `ten_int_alpha`, `ten_int_beta`, `ten_canary` with all 13 feature flags ON), and [`.github/workflows/ci-step10.yml`](../../.github/workflows/ci-step10.yml).
- **Rule 85 Fix Lane & Protected-Code Defect Remediations (`10B.2`):**
  - Added [`security/fix_requests/FIX_REQUEST_TEMPLATE.md`](../../security/fix_requests/FIX_REQUEST_TEMPLATE.md), [`core/readiness/fix_lane.py`](../../core/readiness/fix_lane.py), [`scripts/check_fix_lane.py`](../../scripts/check_fix_lane.py), [`scripts/reseal_baselines_for_fix_lane.py`](../../scripts/reseal_baselines_for_fix_lane.py), and generated [`security/fix_requests/TRACKER.md`](../../security/fix_requests/TRACKER.md).
  - Created & implemented `fix-001` through `fix-007` (`security/fix_requests/fix-001.md`..`fix-007.md`) plus additive SQLite/PG16 migrations `0036` and `0037`:
    - `fix-001`: Ported Step 2 `ActionGateway` `tenant_scope`, `Decimal` minor-unit math, two-phase `reserve`/`settle`/`release`, monthly spend ledger, and fail-closed policy/evidence persistence (preserving unseeded unit-test FK compatibility).
    - `fix-002`: Ported Step 2 company-scoped `AgentCertificationService` (eliminating embedded spec self-certification) and pre-tool runtime budget checks.
    - `fix-003`: Eliminated hardcoded 92.0 peer critic scores, spoofed caller `human_decision` approval, unverified task completion, SOP synthetic `MODEL`/`HUMAN` stubs, and duplicate/wrong-role approvals.
    - `fix-004`: Fixed real defect found running `scripts/step3_scenario.py` (`OriginBoundSecretVault` MAC failure on superseded key-rotated entries).
    - `fix-005`: Fixed real defect found running `python3 scripts/step7_scenario.py` / `step7_redteam.py` directly (`ModuleNotFoundError: No module named 'core'`).
    - `fix-006`: Wired `ensure_integration_bootstrap()` into API and worker startup so process-local flags and durable spend caps are hydrated.
    - `fix-007`: Added `enterprise_killswitch_matrix` to the base schema so `ActionGateway` Step 1 works on a fresh PostgreSQL database before any lazy `KillSwitchMatrix` construction.
- **Cross-Step Contract Tests (`10B.3`):**
  - Implemented [`core/readiness/contracts.py`](../../core/readiness/contracts.py) and [`tests/test_step10b_cross_step_contracts.py`](../../tests/test_step10b_cross_step_contracts.py) exercising `gateway -> workflows`, `workflows -> runtimes`, `runtimes -> tools`, `tools -> hands`, `billing -> budgets`, and `packs -> overlays`.

## 2. Failing-First Proof & Verification Commands
- Step 10B remediation & hardening verification after `reviewer` (`f6176580`) findings:
  - Failing-first remediation tests before patching (`test_03_pg_0036`, `test_03_pg_0037`, `test_02b_human_layer`, `test_05_pre_fix_sha`, `test_01_gateway_to_workflows`, `test_02_preservation`): `6 failed`.
  - Pre-fix Steps 1–9 baseline regression: `617 passed, 4 skipped in 96.63s`.
  - Post-remediation targeted Step 10A/10B + preservation + core security regression suite: `100 passed in 26.70s`.
  - Full repo `pytest tests/` sweep: `2,845 passed, 32 skipped, 1 failed` (`tests/test_ui_shell_smoke.py` failed solely due to offline external font fetch `fonts.googleapis.com` in Termux sandbox).
  - All 11 scenario/red-team scripts (`step1`..`step9`, `step6_redteam`, `step7_redteam`): `PASS` (exit `0`).
  - Rule 25/34 linters (`anti_bypass_linter.py`, `anti_evasion_linter.py`) & `0036`/`0037` SQLite migration validation: `PASS`.
  - Branch CI run `46224944447`: integration environment **PASS**, cross-step contracts **PASS**, Rule 85 fix lane **FAIL** only on unsigned fix requests.
- Strict fix-lane CI gate (`python3 scripts/check_fix_lane.py`): `EXIT 1` (reports all 7 fixes structurally valid and awaits external OpenCode + Owner signatures).
  - Re-audit (`reviewer` subagent): running on remediated state prior to Commit 2.

## 3. Claims & Invariants for Appendix A Verification
- Every protected file modified since `step10-baseline` (`4017ba8`) is accounted for inside `fix-001`..`fix-007` with exact `pre_fix_sha256` and `post_fix_sha256`.
- `scripts/check_fix_lane.py` strictly exits `1` whenever any protected file lacks a fix request or any fix request lacks external OpenCode approval + Owner signature digest.
- Zero plaintext secrets or `:latest` image tags appear in `docker/docker-compose.integration.yml` or `docker/status/docker-compose.status-cell.yml`.
