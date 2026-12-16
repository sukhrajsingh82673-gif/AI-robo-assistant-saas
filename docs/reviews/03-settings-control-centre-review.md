# OpenCode Review: Prompt 03 — Settings Control Centre

**Branch:** `settings-control-centre`
**Base:** `main` @ `8453f707258bcd88540e3dc0d26781bd26546ea4`
**Branch head before this review's blocker repair:** `a0d09d526e02a09e7384122d417a94093185311b`
**Review date:** 2026-12-15
**Verdict:** **PASS for local pre-signoff; not GA and not owner-signed.** All Prompt 03/03b local test gates are green after `fix-072` and `fix-073`, including a real PostgreSQL 18 runtime run of the CI test sequence. PostgreSQL 16, live CI, and the signed acceptance gate remain external.

No code was merged, pushed, signed, or attested during this review. No secret values are reproduced below. `fix-071`, `fix-072`, and `fix-073` remain unsigned (`owner_signature.signed: false`).

## Blockers found and repaired

1. **CI could pass without PostgreSQL.** Prompt 03 tests set `ZONATA_DB_PATH`, and the old `core/db.py` selected SQLite whenever that path was set and `APP_ENV != production`, even with `ZONATA_DB_DIALECT=postgresql` / `DATABASE_URL`. The PostgreSQL 16 job name therefore did not prove PostgreSQL execution.
   - Repaired: explicit `ZONATA_DB_DIALECT=postgresql` now wins in `core/db.py`.
   - Repaired: `.github/workflows/ci.yml` now pins `ZONATA_DB_DIALECT: postgresql` on the Prompt 02/03/03b PostgreSQL 16 step.
2. **UI smoke depended on a remote font stylesheet.** `web/index.html` loaded Google Fonts; offline jsdom produced `jsdomError: Could not load link` and exited 1 even when every check passed.
   - Repaired: removed the remote font links. The existing `--ura-font` / `--ura-mono` system stacks remain in use.
3. **`fix-071` claimed an unchanged file as new.** `security/OWNER_BETA_ATTESTATION.md` existed on `main` with sha256 `85fd3e64411147b7becb9197a5c7441fec1caa2e0b0f150b964a3ecc1d8d0b7d`, but `fix-071` recorded it as `NEW` relative to `main` with an all-zero pre-hash.
   - Repaired: removed the misleading `main`-relative entry from `fix-071`.
   - Repaired: `fix-072` now registers the file as new relative to `step10-baseline` (the file is absent at commit `4017ba8`, so its baseline pre-hash is legitimately all-zero). The preservation structural check therefore covers it pre-signoff; the strict signed gate still refuses until independent review and owner sign-off. The file itself is not modified.
4. **PostgreSQL runtime paths lacked the tenant context and lazy schema guards that SQLite masked.** The settings HTTP handlers did not bind `zonata.tenant_id`, so PostgreSQL forced RLS rejected writes with `42501`. Runtime settings/usage reads also ran without context and silently fell back to fail-closed defaults, hiding token caps and ledger entries. `SecretVault` and settings schema bootstrap attempted DDL through the non-owner application role, and the legacy effective-settings cache did not validate revisions under RLS. A tie in audit timestamps also returned the wrong "previous value".
   - Repaired by `fix-073`: wrap settings, usage-ledger, legacy-cache, and LLM cap/ledger paths in the tenant/company scope; skip existing PostgreSQL DDL for settings and secret-vault tables; bootstrap the vault as the owner in CI; order audit metadata by version before the random audit id; and raise CI pilot capacity for the two sequential settings suites.

## Acceptance matrix

### 1. Branch and working state — PASS (local), remote UNVERIFIED
Branch state at the start of this review, before the final `fix-072` commit:
```text
$ git rev-parse --abbrev-ref HEAD
settings-control-centre
$ git rev-parse HEAD
a0d09d526e02a09e7384122d417a94093185311b
$ git rev-parse main
8453f707258bcd88540e3dc0d26781bd26546ea4
$ git ls-remote --heads origin settings-control-centre
(no output)
```
`origin/settings-control-centre` does not exist. The branch carries the local `fix-072` commits described here; this review is committed with them. No push was attempted.

### 2. Fix-lane structural scope — PASS
```text
validate_fix_lane PASS errors 0
validate_protected_changes PASS changed_protected 45 errors 0
```
`fix-072` covers `.github/workflows/ci.yml`, `core/db.py`, `docs/reports/GAP_REGISTER.md`, and `web/index.html`; the `fix-071` bad owner entry is gone. Strict signatures still fail closed by design:
```text
strictly_signed 38
structurally_valid 72
total_fixes 72
pending_external_review 34
pending_owner_signature 34
```

### 3. Baseline reseal — PASS
```text
Updated fix-lane digests in docs/baselines/STEP1-5_BASELINE.json
Updated fix-lane digests in docs/baselines/STEP1-6_BASELINE.json
Updated fix-lane digests in docs/baselines/STEP1-7_BASELINE.json
Updated fix-lane digests in docs/baselines/STEP1-8_BASELINE.json
Updated fix-lane digests in docs/baselines/STEP1-9_BASELINE.json
```
The diff changes only per-file hash values and the cascading baseline-file hashes; baseline key sets and entry counts are unchanged. No signature, reviewer, owner, or status field changed.

### 4. Prompt 03/03b settings regression — PASS
```text
$ ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_settings_registry_phase1.py \
  tests/test_settings_v2_phase2.py tests/test_settings_v2_ui_smoke.py \
  tests/test_enterprise_settings_center.py tests/test_settings_enterprise_qualification.py \
  tests/test_prompt02_records_company.py tests/test_prompt03_settings_control_centre.py \
  tests/test_prompt03b_settings_repairs_and_control.py tests/test_settings_coverage_ratchet.py \
  tests/test_ui_shell_smoke.py
164 passed in 253.27s
```
This uses the same `ZONATA_TEST_MODE=1` setting as CI. Without it, a full local run can hit the tenant/IP fairness limiter after many UI/API tests and produce transient 429-dependent UI failures; the targeted 03b transient-429 test is green.

### 5. UI shell and C2/C11 — PASS after font repair
```text
$ pytest -q tests/test_ui_shell_smoke.py
1 passed in 37.38s
```
Before the repair the same test exited 1 with:
```text
jsdomError: Could not load link: "https://fonts.googleapis.com/css2?..."
RESULT: all checks passed
assert 1 == 0
```
Prompt 03 C2/C11 now passes in the final 164-test run, including tampered-localStorage rejection, export JSON without secrets, 390px phone render, reset/history controls, and no horizontal overflow.

### 6. Coverage registry — PASS
```text
total 330
enforced 159
not_applied 159
action 2
hidden 4
locked_by_platform 6
```
`159 + 6 = 165` claimed enforced. The six platform locks are included in the enforced total. The `159` `NOT_APPLIED` settings remain scheduled for Prompts 04/05/06; this branch does not claim runtime behavior for them.

### 7. Tenant isolation and RLS (static + local SQLite) — PASS
- Migration `migrations/pg/0046_step12_p3_settings_control_centre.sql` gives `llm_usage_ledger`, `settings_user_migration_state`, `settings_values`, `settings_audit`, `secrets`, `settings_presets`, and `user_company_roles` a `tenant_id`, `ENABLE/FORCE ROW LEVEL SECURITY`, and tenant policies.
- The PostgreSQL wrapper applies transaction-scoped `set_config('zonata.tenant_id', ...)` and `company_id` in `PostgresConnectionWrapper._apply_rls_context`.
- Real-HTTP matrix: cross-tenant protected `403 LOCKED_BY_PLATFORM`; cross-tenant ordinary `403 PERMISSION_DENIED`; cross-tenant organization scope `403 PERMISSION_DENIED`; cross-tenant bulk `403 PERMISSION_DENIED`; same-tenant ordinary `200`.

### 8. RBAC and secrets — PASS
- Member protected write `403 LOCKED_BY_PLATFORM`; member ordinary write `200`; member bulk `200`; protected bulk `403 LOCKED_BY_PLATFORM`; import preview/import `200`; oversized migration `413 PAYLOAD_TOO_LARGE`.
- Preset apply and Safe mode require `agents.manage` and return `403 PERMISSION_DENIED` for a member.
- Agent ordinary write is `202 APPROVAL_REQUIRED`; bulk is also `202` and cannot be atomic; agent protected write is `403 LOCKED_BY_PLATFORM`; agents may never write secrets.
- Secret matrix using `llm_api_key`: member without `secrets.manage` `403`; agent `403`; cross-tenant `403`; owner `200`. Export/audit/values/secrets responses contained no canary; server log and DB bytes contained no plaintext canary.

### 9. Fail-closed and side effects — PASS
With the settings resolver patched to raise:
```text
/readyz          503 UNREADY  (KMS baseline rule 41, not settings)
login            200
registration     201
/api/auth/me     200
/api/companies   200
export           500 INTERNAL_ERROR
terminal         403 SETTING_DISABLED   SETTINGS_UNAVAILABLE fail-closed
LLM chat         500 INTERNAL_ERROR     no output
```
There is no owner auth or menu lockout. The `/readyz` 503 is the production KMS/OpenBao requirement, not a settings failure. Export and LLM chat fail strictly but ungracefully; they are not lockout paths.

### 10. Runtime enforcers — PARTIAL
Proven over real HTTP:
- `max output tokens`: set 37, provider `max_tokens=37`.
- Department daily token cap: first `200`, second `429 TOKEN_CAP_EXCEEDED`.
- Max upload: `413 FILE_TOO_LARGE`.
- Coworker hours: closed `403 SETTING_DISABLED`, open `200`.
- Terminal allow-list: blocked `403 SETTING_DISABLED`, allowed `200`.
- Parallelism clamp and agent-type/department disable are covered by the green 03b suite; standalone ad hoc probes were inconsistent because of setting-version conflicts and are not used as primary evidence.

Not behavior-proven in this environment:
- **Antivirus upload enforcement:** Prompt 03 storage is absent, so both enabled and disabled return `503 STORAGE_NOT_CONFIGURED`; the provider matrix itself is verified (staging flag -> `StagingTestDataAntivirusProvider` / `SANDBOX` / `truth_status: PARTIAL`; all other environments -> `NotConfiguredAntivirusProvider` / `NOT_CONFIGURED`).
- **Retention enforcement:** the direct `invoice` probe returned `422`; a general-document probe with `records_retention_years_general` was not completed.
- **Spend cap:** the direct probe hit a foreign key because the temp DB lacked `comp_primary`; coverage is from `tests/test_settings_enterprise_qualification.py` in the green suite.

### 11. PostgreSQL runtime — PASS on PostgreSQL 18.7; PostgreSQL 16 UNVERIFIED
A real PostgreSQL server was available locally only as PostgreSQL 18.7, not the CI-pinned 16.4. The CI setup was reproduced with the owner role `zonata_ci_user`, the non-owner application role `zonata_p02_app` (`NOSUPERUSER NOBYPASSRLS`), forced RLS, the common settings schema, PG migrations `0045`/`0046`, and application-role table grants.

Final CI-equivalent run:
```text
DATABASE_URL=postgresql://zonata_p02_app:...@127.0.0.1:55432/zonata_ci_contract
ZONATA_DB_DIALECT=postgresql
ZONATA_TEST_MODE=1
MAX_DESIGN_PARTNER_ORGS=10
pytest -q tests/test_prompt03_settings_control_centre.py \
  tests/test_prompt03b_settings_repairs_and_control.py
19 passed in 116.42s
```

Blockers found and fixed during this run are recorded in `fix-073`: RLS context on settings/usage/cache paths, non-owner DDL in settings and `SecretVault` bootstrap, audit tie ordering, and the sequential-suite pilot cap. PostgreSQL 16.4 and the live CI job remain unexecuted here.

### 12. Build and generated truth — PASS
```text
$ npm run build
EXIT=0
$ python3 scripts/check_generated_reports_fresh.py
Generated report freshness: PASS (tracker, gap register, capability table)
```
```text
$ ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_step10a_gap_register.py \
  tests/test_step10b_fix_lane.py tests/test_step10_preservation_missing_tag.py
12 passed in 42.01s
```

### 13. Step 10 preservation — PASS (structural pre-signoff)
```text
$ ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_preservation_step10.py
5 passed in 44.59s
```
The previously red `security/OWNER_BETA_ATTESTATION.md` path is covered by `fix-072` as a `step10-baseline` addition with an all-zero baseline pre-hash. `fix-072` is structural only and unsigned; the strict signed gate still rejects until independent OpenCode review and owner sign-off. The file content is unchanged by this branch.
```text
$ ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_step6_preservation_contract.py \
  tests/test_preservation_step7.py tests/test_preservation_step8.py \
  tests/test_preservation_step9.py tests/test_preservation_step10.py \
  tests/test_step10b_fix_lane.py tests/test_step10_preservation_missing_tag.py \
  tests/test_step10a_gap_register.py
37 passed in 79.78s
```
Combined settings + preservation gate:
```text
201 passed in 345.42s
```

### 14. Live CI / remote branch — UNVERIFIED
There is no GitHub authentication, Render access, or remote `settings-control-centre` branch in this environment. Live CI status, staging deployment, and real Chromium behavior are unverified. Only JSDOM is available locally.

### 15. Final enforcement split and export investigation - fix-074
The final pass separates "enforcer symbol exists" from "behaviour test proves it":

```text
total                    330
enforced (tested)         10
wired, not yet tested    149
locked by platform         6
not applied yet          159
action                     2
hidden                     4
```

The ten registered behaviour tests cover `ai_max_output_tokens_summarising`, `usage_daily_tokens_cap_department`, `usage_token_cap_action`, `agent_disabled_types`, `agent_behavior_preset`, `wf_max_concurrent_agents`, `coworker_enabled`, `files_max_upload_mb`, `ai_prompt_injection_guard`, and `cost_global_budget_monthly`. All other wired live settings are labelled "Wired, not yet tested"; they are not claimed as behaviour-proven.

The five still-untested named behaviours (antivirus upload, co-worker working hours, terminal allow-list, records retention, and user-scope override precedence) are recorded in `docs/reports/GAP_REGISTER.md` with owners and later prompts. The same register records the hardcoded CI-only PostgreSQL test credentials in `.github/workflows/ci.yml` lines 360, 361 and 370, and the fact that the `fix-073` review was authored by the same tool as the fix.

The earlier `export 500` observation came from `/api/settings/v2/export`, not the company export route. `GET /api/v1/companies/<id>/export` now has a regression test that patches both settings lookup paths to raise `RuntimeError`; it still returns the generated company export (`200`, real PDF/ZIP bytes). No export endpoint change was needed.

## Release statement
This branch is **not public GA**. All Prompt 03/03b local verification gates are green, but formal acceptance still requires:
- a real PostgreSQL 16 run of the corrected CI step (PostgreSQL 18.7 is green locally);
- external OpenCode review and owner signature for the fix lane (`fix-071`, `fix-072`, `fix-073`, and the still-unsigned older requests);
- owner confirmation of the tool-authored beta attestation before any signed acceptance;
- completion of the remaining `159` `NOT_APPLIED` settings in later prompts;
- storage-backed upload/AV and retention behavior proof.
