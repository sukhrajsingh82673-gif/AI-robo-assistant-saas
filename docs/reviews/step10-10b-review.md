# OpenCode Review: Sub-Step 10B

## Reviewer Status
**Sub-Step:** 10B — Rule 85 Fix Lane, Integration Environment & Cross-Step Contracts  
**Result:** **FAIL — BLOCKERS FOUND**  
**Reviewer:** OpenCode independent Appendix A review  
**Scope:** Commit `417723e` plus the uncommitted 10B working tree in `step10-release-candidate`  
**OpenCode approval digest:** **NOT ISSUED**. `fix-001`..`fix-005` must remain `PENDING_EXTERNAL_OPENCODE_REVIEW`.

## Independent Verification Performed
- Cumulative preservation: `STEP1-5`..`STEP1-9` all **PASS** (`STEP1-9`: `2,361` verified, `3` dynamic skipped, `2,364` entries).
- Working-tree diff with signatures relaxed: **PASS** (`81` allowed changes). Strict signatures correctly fail because the five fix requests are unsigned; that is expected pending review, not a defect by itself.
- Targeted Step 10A/10B + preservation + core security suite: **100 passed in 28.73s**.
- All 11 Step 1–9 scenario/red-team scripts: **exit 0**.
- `anti_bypass_linter.py` and `anti_evasion_linter.py`: **PASS**.
- `gitleaks detect --no-git`: **no leaks found** (but it does not catch the CI credential literals below).
- `scripts/check_fix_lane.py`: **exit 1** with five `UNSIGNED_FIX_REQUEST` records; expected until signatures exist.
- `scripts/integration_bootstrap.py --role host-harness`: **exit 0** after printing bootstrap JSON, confirming the one-shot behavior described below.
- GitHub public API: main `4017ba8` has four successful workflows; branch `step10-release-candidate` has **zero** workflow runs.

## Blockers

### B1. Integration feature flags and spend caps are process-local and never reach the API/worker
**Evidence**
- `core/readiness/integration_env.py:149-176` creates a local `OpenFeatureProvider()` and `CostCapManager()`, sets flags/caps, and returns a JSON summary.
- `core/flags/openfeature_provider.py:33-41` stores flags only in `self._flags` / `self._tenant_flags` dicts.
- `core/billing/cost_caps.py:24-26` stores caps only in `self._caps`.
- `docker/docker-compose.integration.yml:248-267` runs `scripts/integration_bootstrap.py --role host-harness` with `restart: unless-stopped`.
- `scripts/integration_bootstrap.py:64-71` bootstraps, prints, and **returns** for `host-harness`; it is not a long-running harness.

**Impact:** The API and worker processes never see the 13 “all flags ON” settings or the spend caps. The harness exits and is restarted in a loop. This invalidates the 10B claim that integration tenants are seeded with all flags ON and makes the integration environment non-production-like.

**Required fix:** Persist flags/caps in PostgreSQL or a shared provider that API/worker read; or run the bootstrap in each consuming process. Make the harness a real long-running service or change `restart` to `no`. Add a cross-process test proving an API/worker process observes the seeded flags/caps.

### B2. The status-cell probe cannot start because its image has no Python dependencies
**Evidence**
- `docker/status/docker-compose.status-cell.yml:7-22` uses `python:3.11.10-slim`, mounts the repo, and runs `scripts/integration_bootstrap.py` with no `pip install`.
- `scripts/integration_bootstrap.py:19-23` imports `core.readiness.integration_env` at module import time.
- `core/readiness/integration_env.py:15` imports `yaml`; `PyYAML` is only in `requirements.txt`, not in the `python:3.11.10-slim` image.
- `TARGET_GATEWAY_URL` defaults to `http://host.docker.internal:8080/readyz` (`docker-compose.status-cell.yml:16`) with no `extra_hosts: host-gateway` for Linux Docker.

**Impact:** The probe exits with `ModuleNotFoundError: No module named 'yaml'`; the status cell never produces `status.json`; the CI curl check and the claim of a “working `status-page-probe`” are false.

**Required fix:** Build a probe image from the repo requirements (or install the minimal dependencies), add Linux `host.docker.internal` mapping, and boot the status cell in CI as an actual smoke test.

### B3. The main 18-service integration stack is never booted in CI
**Evidence**
- `.github/workflows/ci-step10.yml:78-94` builds the API/worker/ingress images, then boots **only** `docker/status/docker-compose.status-cell.yml`.
- The workflow never runs `docker compose -f docker/docker-compose.integration.yml up -d` or waits for the main services.
- The later cross-step job uses GitHub Actions service containers (`ci-step10.yml:96-181`), not the Compose topology.

**Impact:** There is no evidence that the main Compose stack starts, that Postgres/Temporal/OpenBao/Keycloak/SeaweedFS wiring works, or that the cross-step contracts run against the declared integration environment. The job name “Rebuild Integration Environment” overstates what is tested.

**Required fix:** Boot the main stack in CI, wait for health, run cross-step/smoke tests against it, and archive logs. Do not claim integration-environment qualification without a real Compose boot.

### B4. Plaintext credentials are committed in the Step 10 CI workflow
**Evidence**
- `.github/workflows/ci-step10.yml:106` hardcodes `POSTGRES_PASSWORD: ci_integration_pg_password_2026`.
- `.github/workflows/ci-step10.yml:152` embeds the same password in `DATABASE_URL`.
- `.github/workflows/ci-step10.yml:158` hardcodes `KMS_MASTER_KEY: integration_ci_ephemeral_kms_key_32chars!`.

**Impact:** Violates the Step 10 “zero plaintext secrets” requirement and the repository’s no-secrets rule. The values are now in git history. `STEP10_REPORT.md:34` claims “zero plaintext secrets”, which is contradicted by this workflow.

**Required fix:** Generate ephemeral credentials in-step and pass them via `$GITHUB_ENV`/`env`, or use GitHub Actions secrets. Remove the literals from the commit/history and rotate if they were ever usable.

### B5. PostgreSQL role initialization is broken by psql interpolation inside a dollar-quoted DO block
**Evidence**
- `docker/init-db-roles.integration.sh:16-31` places `:'app_pw'`, `:'worker_pw'`, `:'migrator_pw'`, and `:'backup_pw'` inside `DO $$ ... $$`.
- PostgreSQL psql documents that variable interpolation “will not be performed within quoted SQL literals and identifiers” (`https://www.postgresql.org/docs/current/app-psql.html`). A dollar-quoted block is such a literal, so `:'app_pw'` reaches PL/pgSQL as literal text and the `DO` block fails to parse.
- The script is the Postgres init entrypoint (`docker/docker-compose.integration.yml:33`), so role creation fails before the API/worker can connect.

**Impact:** `zonata_app`, `zonata_worker`, `zonata_migrator`, and `zonata_backup` are not created; the integration stack cannot authenticate to Postgres.

**Required fix:** Use `\gexec` with `SELECT format(...)`, pass values via `current_setting`/`set_config`, or create roles outside the `DO` block. Add a PG16 init test.

### B6. No CI run exists for `step10-release-candidate`
**Evidence:** GitHub public API returns `total_count: 0` for branch `step10-release-candidate`; the four green runs are on main `4017ba8`.

**Impact:** The new `ci-step10.yml` has never executed. Rule 87/90 require independent CI/soak evidence; the current handoff’s “remains gated on GitHub Actions CI” is accurate but means 10B has no CI qualification yet.

**Required fix:** Push the branch (never main), run the workflow, and attach run IDs. Note that the workflow currently contains B2/B4/B5 and will fail until they are fixed.

## Major Findings
- **Browser worker is a no-op:** `docker/docker-compose.integration.yml:269-284` starts Playwright with `sleep infinity`; it does not run a browser worker or Playwright test. The `browser_worker_pool` flag is therefore not actually exercised. This is consistent with the known `capability:browser = NOT_IMPLEMENTED` gap, but 10B should not present it as a live integration service.
- **OpenBao is not initialized/unsealed:** `config/openbao-integration.hcl` starts a sealed file-backed server; no bootstrap step performs `bao operator init`/`unseal`. `zonata-api` depends only on `service_started` (`docker-compose.integration.yml:214-215`), so the stack can start while the vault is unusable. The gap register already records `capability:secrets` as `sandbox_openbao`, so this is a known limitation, not a hidden pass.
- **Postgres WAL archiving is enabled without an archive command:** `docker-compose.integration.yml:23-30` sets `archive_mode=on` but no `archive_command`; WAL can accumulate. Add a valid archive command or disable archive mode for the integration cell.
- **Report truthfulness:** `docs/reports/STEP10_REPORT.md:34` claims zero plaintext secrets and `:35`/`:51` claim a working status probe. Both are contradicted by B2 and B4. The report must be corrected before any pass claim.

## Verdict
10B is **FAIL**. The fix-lane mechanics and targeted tests are directionally sound, but the integration environment is not functional or independently evidenced: flags/caps are process-local, the status probe cannot start, the main stack is never booted in CI, the DB init script is broken, and CI contains plaintext credentials. No OpenCode approval digest is issued for `fix-001`..`fix-005`; they remain pending.

## Re-Review Addendum — 2026-11-29

The builder applied the following fixes in this change set:

- **B1:** `ensure_integration_bootstrap()` now hydrates flags and durable spend budgets in each API/worker process; `host-agent-harness` is a one-shot init service (`restart: "no"`). API/worker wiring is covered by `fix-006` and `tests/test_step10b_integration_bootstrap_wiring.py`.
- **B2:** The status probe no longer imports the Compose validator at module load; it uses only stdlib plus `core.status.probe`. Linux `host.docker.internal` mapping was added.
- **B3:** CI now boots the main Compose cell, waits for `/readyz`, captures logs, and tears it down.
- **B4:** Plaintext CI DB/KMS credentials were removed; Postgres CI uses trust auth and KMS is generated in-step.
- **B5:** Role creation now uses `format(...)` + `\gexec`, so psql variables are interpolated outside the dollar-quoted block.

Remaining blocker: all Rule 85 signatures/reviews (`fix-001`..`fix-007`). **B6 is resolved**: run `46224944447` boots the main integration cell and passes cross-step contracts; the Rule 85 fix lane is the only failing job and fails only on unsigned fix requests. The integration cell now uses an ephemeral dev-mode OpenBao (CI-generated root token, unsealed) and the migrator creates API-owned tables plus `outbox_events` before readiness. Earlier runs fixed the unpushed baseline tag, `--require-hashes` install, Temporal healthcheck, and the fresh-PostgreSQL `enterprise_killswitch_matrix` gap (`fix-007`). The local Step 10 suite is green (`55 passed`) and legacy targeted regression is `72 passed`. This addendum does not issue an OpenCode approval digest and does not change the verdict from **FAIL** until the signatures are resolved.
