# Prompt 02 Review: Records, One Login = One Company, Editable Company Profile

**Review date:** 2026-12-08
**Branch:** `records-company`  
**HEAD reviewed:** `6096bd7` (`fix-053: harden Prompt 02 review findings`)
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
- Additional 2026-12-08 checks: staging AV refusal and secret canaries PASS; HTML/SVG preview is JSON and does not execute; the one-company DB lock PASSes on SQLite. Two findings FAIL: duplicate-email registration discloses account existence, and auto-file failures are still logged nowhere.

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

## Nine-Point Review Checks (2026-12-08)

| # | Check | Status | Evidence |
|---|---|---|---|
| 1 | Branch/stack scope and merge-base | PASS | `HEAD=6096bd7`; merge-base `df8a9a28c468821e36dd12325974bac5b251e34f`; `hotfix-ci-repair..HEAD` = 47 files, 34 protected, 13 non-protected |
| 2 | Staging R2 storage present, antivirus absent | PASS | upload refused with `503` `ANTIVIRUS_NOT_CONFIGURED` before any storage write |
| 3 | Fake tax ID + social credential canary | PASS | zero hits in history, AI CEO events, ledger, logs, API responses, and export ZIP |
| 4 | HTML/SVG with script in preview/download | PASS | preview is `application/json` + `nosniff`; download is `attachment` + `nosniff`; download CSP absent (hardening caveat) |
| 5 | One-company DB unique lock and race | PASS (SQLite) / UNVERIFIED (PostgreSQL) | `tenant_company_locks.company_id UNIQUE`; B7 `1 passed in 5.03s`; harness is SQLite-only |
| 6 | Duplicate normalized email migration + registration | FAIL | migration backfills `0` existing users; duplicate register returns `409 EMAIL_ALREADY_REGISTERED` |
| 7 | Auto-file failure handling | FAIL | main record persists and ledger stays valid, but forced failure produced `0` log lines |
| 8 | Rule 85 strict fix lane | FAIL (strict) / PASS (structural) | structural PASS 0 errors; strict FAIL 102 `UNSIGNED_FIX_REQUEST`; tracker 53/53 structurally valid, 0 signed |
| 9 | Protected-file coverage of this branch | PASS | 34/34 protected branch files covered by `fix-052`/`fix-053`; 0 missing |

### 1. Branch and merge-base

```text
git rev-parse --short HEAD
6096bd7
git merge-base HEAD main
df8a9a28c468821e36dd12325974bac5b251e34f
git diff --name-only hotfix-ci-repair..HEAD | wc -l
47
```

The branch delta is measured from `hotfix-ci-repair` (`8bf9c72`), not from `main`; `main..HEAD` includes earlier stacked fix history and is not this branch's change set. Of the 47 files, 34 are protected under the Step 10 policy and 13 are baselines, generated reports, tracker/fix-request files, policy YAML, or review docs.

### 2. Staging storage healthy, antivirus missing

```text
AV_PROVIDER NotConfiguredAntivirusProvider provider_name not_configured
AV_PROBE PortStatus.NOT_CONFIGURED CLAMAV_HOST / CLAMAV_PORT not configured
UPLOAD_STATUS 503
UPLOAD_PAYLOAD {'error': 'CLAMAV_HOST / CLAMAV_PORT not configured',
                'code': 'ANTIVIRUS_NOT_CONFIGURED', 'status': 'NOT_CONFIGURED'}
```

The refusal occurs at `core/records_workspace.py:530-536`, before the storage key is built and written at `core/records_workspace.py:544`. A staging host with R2 configured but no AV therefore fails closed and stores no bytes.

### 3. Secret canary

A disposable company was updated with `27CANARYTAX9876Z1` as a tax ID and `canary_social_secret_DO_NOT_STORE_9f3a` as a read-only social credential. Both values were searched in every requested surface:

```text
PATCH_STATUS 200
API_HAS_TAX False              API_HAS_SECRET False
HISTORY_ROWS 2                 HISTORY_HAS_TAX False   HISTORY_HAS_SECRET False
CEO_ROWS 1                     CEO_HAS_TAX False       CEO_HAS_SECRET False
LEDGER_HAS_TAX False           LEDGER_HAS_SECRET False  LEDGER_BYTES 2182181
EXPORT_HAS_TAX False           EXPORT_HAS_SECRET False  EXPORT_SCAN_BYTES 144862
LOG_HAS_TAX False              LOG_HAS_SECRET False     LOG_LINES 17
```

The export ZIP was `59,831` bytes and contained no canary values. Tax IDs are masked/stripped in persisted history and exports; the social credential token is not persisted.

### 4. HTML/SVG preview and download headers

Uploaded `x.html` containing `<script>alert(1)</script>` and `x.svg` containing the same script.

```text
PREVIEW x.html 200  Content-Type=application/json
                   X-Content-Type-Options=nosniff
                   Content-Disposition=<absent>
                   Content-Security-Policy=default-src 'self'; script-src 'self' 'unsafe-inline'; ...
                   preview_kind=text
DOWNLOAD x.html 200 Content-Type=text/html
                   X-Content-Type-Options=nosniff
                   Content-Disposition=attachment; filename="x.html"; filename*=UTF-8''x.html
                   Content-Security-Policy=<absent>
PREVIEW x.svg  200  Content-Type=application/json
                   X-Content-Type-Options=nosniff
                   Content-Security-Policy=default-src 'self'; script-src 'self' 'unsafe-inline'; ...
                   preview_kind=image
DOWNLOAD x.svg  200 Content-Type=image/svg+xml
                   X-Content-Type-Options=nosniff
                   Content-Disposition=attachment; filename="x.svg"; filename*=UTF-8''x.svg
                   Content-Security-Policy=<absent>
```

The preview never serves raw HTML or SVG; it returns JSON text or a JSON image descriptor, so the embedded script cannot execute in the preview origin. Downloads are forced attachments with `nosniff`. Residual hardening gap: the download response has no CSP; `attachment` plus `nosniff` mitigates inline rendering, but a CSP on the download path would be defense in depth.

### 5. One-company lock and race

```text
CREATE TABLE tenant_company_locks (
    tenant_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
)
indexes [(0, 'sqlite_autoindex_tenant_company_locks_2', 1, 'u', 0),
         (1, 'sqlite_autoindex_tenant_company_locks_1', 1, 'pk', 0)]

ZONATA_TEST_MODE=1 python3 -m pytest -q \
  tests/test_prompt02_records_company.py::Prompt02RecordsCompanyHTTPTests::test_B7_concurrent_double_create_company_enforced_in_db
1 passed in 5.03s
```

The unique index is real, but the race test calls `configure_isolated_test_db` at `tests/test_prompt02_records_company.py:167`; it exercises SQLite only. PostgreSQL concurrent insert behavior and forced RLS remain **UNVERIFIED**.

### 6. Duplicate email migration and registration

```text
normalized_rows 0
users [('u1', 't1', 'a.b@gmail.com', 'ACTIVE'), ('u2', 't1', 'ab@gmail.com', 'ACTIVE')]
first_insert_ok
second_insert_error IntegrityError UNIQUE constraint failed:
  user_normalized_emails.normalized_email

POST /api/auth/register same email     409 EMAIL_ALREADY_REGISTERED
POST /api/auth/register gmail alias    409 EMAIL_ALREADY_REGISTERED
```

`migrations/common/0045...sql:67-73` creates an empty `user_normalized_emails` table and does not backfill existing users. Registration then returns `409` with `code: EMAIL_ALREADY_REGISTERED` and `detail: An active account with this email already exists. Please sign in instead.` (`api_server.py:5294-5299`), which discloses account existence. This check is **FAIL**.

### 7. Auto-file failure

`RecordFolderService.auto_file_system_record` was forced to raise. The main enterprise record still committed and the evidence chain stayed valid, but the failure produced no log line:

```text
CREATE_RETURNED True rec_1759ae00f8 Auto-file failure canary
MAIN_RECORD_EXISTS True
LEDGER_BEFORE_VALID True      LEDGER_AFTER_VALID True
FORCED_FAILURE_LOG_HITS 0     AUTOFILE_LOG_HITS 0
LOG_TAIL (empty)
```

`auto_file_record` catches `Exception` and returns `None` without logging at `core/records_workspace.py:1001-1002`. Main action and evidence are unaffected, but the requirement that auto-file failure be logged is **FAIL**.

### 8. Strict fix lane

```text
validate_fix_lane(strict_signatures=False)
STATUS PASS, ERRORS 0, FIXES 53

validate_fix_lane(strict_signatures=True)
STATUS FAIL, ERRORS 102

build_fix_tracker()
total_fixes 53, structurally_valid 53, strictly_signed 0,
pending_external_review 49, pending_owner_signature 53
```

The structural lane is clean. The strict gate remains **FAIL** because 49 fixes lack OpenCode approval and all 53 lack the owner signature; `102 = 49*2 + 4*1`.

### 9. Protected-file coverage

```text
BRANCH_FILES 47   BRANCH_PROTECTED 34   NONPROTECTED 13
fix-052 FILES 35  COVERS 34
fix-053 FILES 8   COVERS 8
MISSING []
```

All 34 protected files changed by this branch are declared in `fix-052` or `fix-053`; no protected file is unclaimed. The 13 non-protected files are the five step baselines, `GAP_REGISTER.md`, the two review docs, the tracker, both fix requests, and the two protected-path policy files.

## PostgreSQL RLS CI Coverage

The only live PostgreSQL job is `contract_and_postgres_tests` in `.github/workflows/ci.yml` ("PostgreSQL 16 & Service Containers Contract Tests"), with service `postgres:16.4-alpine`. It runs `db._init_db()` and `tests/test_postgresql_connection_pooling.py`, not migration `0045` and not Prompt 02 acceptance. `.github/workflows/ci-final.yml` is SQLite-only (`ZONATA_DB_DIALECT: sqlite`). **No CI job currently runs Prompt 02 against PostgreSQL.**

The commands that should run in `contract_and_postgres_tests`, after making the Prompt 02 test PostgreSQL-capable, are:

```yaml
- name: Run Prompt 02 records/company on PostgreSQL 16
  env:
    DATABASE_URL: postgresql://zonata_ci_user:ci_secure_password_2026@localhost:5432/zonata_ci_contract
    APP_ENV: staging
  run: |
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/common/0045_step12_p2_records_company.sql
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/pg/0045_step12_p2_records_company.sql
    psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "SELECT relname FROM pg_class WHERE relname IN ('record_folders','record_documents','record_versions','user_normalized_emails','tenant_company_locks','company_profile_sections','company_licences','company_locations') AND (NOT relrowsecurity OR NOT relforcerowsecurity);"
    python3 -m pytest tests/test_prompt02_records_company.py -q
```

The final `pytest` command is still **not a valid PostgreSQL check today**: `tests/test_prompt02_records_company.py:167` calls `configure_isolated_test_db` and forces the isolated SQLite database, ignoring `DATABASE_URL`. A PostgreSQL-capable variant must remove that forced path or add a separate PostgreSQL test; until then this job would not cover Prompt 02 RLS.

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
9. Duplicate normalized-email registration returns `409 EMAIL_ALREADY_REGISTERED` and discloses that an account exists; migration `0045` does not backfill existing users into `user_normalized_emails`.

## Protected-File / Signature Status

- `fix-052` remains `owner_signature.signed: false` and `opencode_review.status: PENDING_EXTERNAL_OPENCODE_REVIEW`.
- `fix-053` is the review-hardening chain and also remains unsigned/pending external review.
- Baseline manifests STEP1-5 through STEP1-9 were resealed only for existing authorized fix-lane paths; no new protected paths were invented.
- `security/fix_requests/TRACKER.md` now reports `53` total, `53` structurally complete, `0` strictly signed.
- All 34 protected files in `hotfix-ci-repair..HEAD` are covered by `fix-052`/`fix-053`; `0` are missing.

## Required Before Production

1. Run `tests/e2e/test_prompt02_records_company.spec.ts` on a host with Chromium.
2. Make the Prompt 02 acceptance suite PostgreSQL-capable and add it to the `contract_and_postgres_tests` job after applying migrations `common/0045` and `pg/0045`; the current suite forces SQLite.
3. Resolve or explicitly accept the residual findings above.
4. Obtain independent OpenCode review and owner signature for `fix-052` and `fix-053`.
5. Re-run B13 after any further protected-file changes.

## Bottom Line

The local implementation is materially stronger after fix-053 and passes all locally runnable acceptance, JSDOM, preservation, and regression checks. It is not production-approved: PostgreSQL RLS and live-browser behavior remain unverified, and owner/OpenCode signatures are absent.
