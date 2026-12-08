# Prompt 02 Review: Records, One Login = One Company, Editable Company Profile

**Review date:** 2026-12-07  
**Branch:** `records-company`  
**HEAD reviewed:** `97b64c8` plus uncommitted review fixes  
**Reviewer:** OpenCode builder review  
**Owner signature:** NOT PROVIDED  
**OpenCode external review:** PENDING_EXTERNAL_OPENCODE_REVIEW  

## Verdict

**CONDITIONAL PASS for local SQLite/JSDOM acceptance; NOT approved for production or owner sign-off.**

- B1-B11: PASS on the local real-server SQLite acceptance suite.
- B12: PASS for JSDOM; **UNVERIFIED** for live Chromium Playwright on Termux ARM64.
- B13: PASS with `131 passed, 0 failed`.
- PostgreSQL forced-RLS behavior: **UNVERIFIED** locally; code now binds tenant scope and fails closed if migration `0045` is absent, but no PostgreSQL server/Docker is available here.
- Rule 85 fix lane: structural PASS with `strict_signatures=False`; strict gate remains FAIL because all historical fixes are unsigned (`102` expected unsigned errors).

## B1-B13 Status

| Item | Status | Evidence |
|---|---|---|
| B1 folders/versions/restore/move/search/soft-delete | PASS | `test_B1_folders_versions_restore_move_search_soft_delete` |
| B2 traversal/absolute/backslash/symlink/control-char rejection | PASS | `SafeJoinUnitTests`, `test_B2_path_traversal_and_abs_paths_refused_over_http`, new control-char cases |
| B3 cross-tenant isolation | PASS (SQLite) | `test_B3_cross_tenant_isolation`; PG forced-RLS unverified |
| B4 staging storage unconfigured -> `503 NOT_CONFIGURED` | PASS | `test_B4_staging_without_storage_returns_not_configured` |
| B5 EICAR refused, no bytes stored | PASS | `test_B5_eicar_antivirus_refuses_and_stores_no_bytes` |
| B6 oversized upload refused | PASS | `test_B6_oversized_upload_refused` |
| B7 concurrent double company create | PASS (SQLite) | `test_B7_concurrent_double_create_company_enforced_in_db`; PG unverified |
| B8 Gmail normalization + Google OAuth status | PASS (SQLite) | `test_B8_gmail_normalization_and_google_oauth_status`; PG unverified |
| B9 editable sections/cockpit/website/auto-file | PASS | `test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event` |
| B10 autonomy-gated social + token secrecy | PASS | same combined B9-B11 test |
| B11 audit history + AI CEO events | PASS | same combined B9-B11 test |
| B12 UI tree/preview/mobile-back + companies UI | PARTIAL | JSDOM `PROMPT02_B12_JSDOM_UI_OK`; live Chromium UNVERIFIED |
| B13 preservation and regression | PASS | `131 passed, 0 failed` combined run |

## Evidence

### Acceptance
```text
ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt02_records_company.py
14 passed in 19.25s
```

The original 11 B1-B11 tests pass, plus new review coverage:
- CR/LF and control-character path rejection.
- Download filename cannot inject HTTP response headers.
- Non-global SSRF addresses are rejected.
- Company-setup and records handlers bind the RLS tenant context.

### Browser
```text
node tests/prompt02_p2_browser_ui.js
PROMPT02_B12_JSDOM_UI_OK
EXIT=0
```

Live Chromium E2E `tests/e2e/test_prompt02_records_company.spec.ts` was not run: Termux ARM64 has no Chromium binary.

### Preservation / Regression
```text
ZONATA_TEST_MODE=1 python3 -m pytest -q \
  tests/test_prompt02_records_company.py \
  tests/test_preservation_step10.py tests/test_step10b_fix_lane.py \
  tests/test_final_p3_records_tree.py tests/test_final_p1_one_company.py \
  tests/test_company_setup.py tests/test_company_deletion_export.py \
  tests/test_enterprise_multi_company_controls.py tests/test_step11_p0_phase0.py \
  tests/test_step11_p1_auth_people.py tests/test_step11_p5_company_runs_itself.py \
  tests/test_prompt01_hotfix.py
131 passed, 6 warnings in 211.86s
```

### Fix lane
```text
validate_fix_lane(strict_signatures=False)
STATUS PASS, ERRORS 0, FIXES 53
```

```text
python3 scripts/check_generated_reports_fresh.py
Generated report freshness: PASS
```

```text
python3 scripts/check_fix_lane.py
EXIT=1
102 errors, all UNSIGNED_FIX_REQUEST
```

## Confirmed Findings and Disposition

### Fixed in fix-053
1. **HTTP response header injection via filename**  
   Before: uploading `evil"\r\nX-Injected: yes.txt` returned `201`; download emitted `X-Injected: yes.txt"`.  
   Fix: reject CR/LF/control characters in safe-join segments and sanitize `Content-Disposition` with ASCII fallback plus RFC 5987 `filename*`.

2. **SSRF allowlist bypass for non-global addresses**  
   Before: `http://100.100.100.200/latest/meta-data/` and `http://100.64.0.1` returned `None` (allowed) under `APP_ENV=production`.  
   Fix: `_validate_public_target` now rejects every `not addr.is_global` address.

3. **PostgreSQL RLS tenant context missing on Prompt 02 paths**  
   Before: company-setup and records handlers called DB code without `_current_tenant_id`; with forced RLS this hides or rejects rows.  
   Fix: tenant scope now wraps company setup, records HTTP dispatch, `auto_file_record`, auth user creation, company lock operations, and `company_state`.

4. **PostgreSQL fail-open table creation**  
   Before: records/profile helpers auto-created tables without RLS when migration `0045` was missing.  
   Fix: PostgreSQL now raises instead of auto-creating those tables; SQLite keeps local auto-create behavior.

5. **Control characters in path segments**  
   Before: `bad\r\nname.txt` was accepted by `validate_single_segment`.  
   Fix: CR/LF and all C0/C1 control characters are rejected.

### Residual / not fixed
1. `assert_safe_existing_file(gen.base_dir, doc["file_path"])` still lacks a tenant argument; it enforces global base confinement but not tenant confinement.
2. `auto_file_record` still swallows exceptions silently; auto-filing failures are not surfaced to operators.
3. Quota enforcement remains check-then-write (TOCTOU) rather than atomic reservation.
4. `CompanySetupService.create_company` commits the company before folders/profile; a later failure can leave partial state.
5. Registration still swallows `acquire_company_lock` failures; the DB lock is the authority, but the caller is not told when it fails.
6. PostgreSQL forced-RLS, migrations, and concurrency were not executed on a real PostgreSQL instance.
7. Live Chromium B12 E2E was not executed.
8. The full-suite background log ended after 54 dots with no summary; no valid full-suite result exists.

## Protected-File / Signature Status

- `fix-052` remains `owner_signature.signed: false` and `opencode_review.status: PENDING_EXTERNAL_OPENCODE_REVIEW`.
- `fix-053` is the review-hardening chain and also remains unsigned/pending external review.
- Baseline manifests STEP1-5 through STEP1-9 were resealed only for existing authorized fix-lane paths; no new protected paths were invented.
- `security/fix_requests/TRACKER.md` now reports `53` total, `53` structurally complete, `0` strictly signed.

## Required Before Production

1. Run `tests/e2e/test_prompt02_records_company.spec.ts` on a host with Chromium.
2. Run the PostgreSQL migration and forced-RLS acceptance tests against a real PostgreSQL instance.
3. Resolve or explicitly accept the residual findings above.
4. Obtain independent OpenCode review and owner signature for `fix-052` and `fix-053`.
5. Re-run B13 after any further protected-file changes.

## Bottom Line

The local implementation is materially stronger after fix-053 and passes all locally runnable acceptance, JSDOM, preservation, and regression checks. It is not production-approved: PostgreSQL RLS and live-browser behavior remain unverified, and owner/OpenCode signatures are absent.
