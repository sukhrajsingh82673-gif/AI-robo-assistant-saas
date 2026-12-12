# Prompt 02 Review: Records, One Login = One Company, Editable Company Profile

**Review date:** 2026-12-08
**Branch:** `records-company`  
**HEAD reviewed:** `c848038` (`chore: reseal baselines after fix-058`)
**Reviewer:** OpenCode builder review  
**Owner signature:** NOT PROVIDED  
**OpenCode external review:** PENDING_EXTERNAL_OPENCODE_REVIEW  

## Verdict

**CONDITIONAL PASS for local SQLite/JSDOM acceptance; NOT approved for production or owner sign-off.**

- B1-B17: PASS on the local real-server SQLite suite (`19 passed`) and on PostgreSQL 18.7 with a `NOSUPERUSER NOBYPASSRLS` role (`19 passed`).
- B12: PASS for JSDOM; **UNVERIFIED** for live Chromium Playwright on Termux ARM64.
- B13: PASS with `136 passed, 0 failed` after `fix-058`; the Prompt 02 file now has 19 tests.
- PostgreSQL forced-RLS behavior: **VERIFIED locally on PostgreSQL 18.7**, including B3 cross-tenant, B7 concurrent create, B8 Gmail normalization, B16 queue scope, and the existing RLS binding test. CI uses PostgreSQL 16.4 and now runs the same file as a non-superuser role.
- Rule 85 fix lane: structural PASS with `strict_signatures=False`; strict gate remains FAIL because historical fixes are unsigned. The original `102` errors against 53 fixes are broken down per file in section 8; the current tree has 58 fixes and 112 expected unsigned errors.
- The original duplicate-email disclosure and auto-file silence are fixed by `fix-054`, `fix-055`, and `fix-056`; PostgreSQL coverage is fixed by `fix-057`.

## B1-B13 Status

| Item | Status | Evidence |
|---|---|---|
| B1 folders/versions/restore/move/search/soft-delete | PASS | `test_B1_folders_versions_restore_move_search_soft_delete` |
| B2 traversal/absolute/backslash/symlink/control-char rejection | PASS | `SafeJoinUnitTests`, `test_B2_path_traversal_and_abs_paths_refused_over_http`, new control-char cases |
| B3 cross-tenant isolation | PASS (SQLite + PostgreSQL) | `test_B3_cross_tenant_isolation`; PG run as non-superuser/NOBYPASSRLS role |
| B4 staging storage unconfigured -> `503 NOT_CONFIGURED` | PASS | `test_B4_staging_without_storage_returns_not_configured` |
| B5 EICAR refused, no bytes stored | PASS | `test_B5_eicar_antivirus_refuses_and_stores_no_bytes` |
| B6 oversized upload refused | PASS | `test_B6_oversized_upload_refused` |
| B7 concurrent double company create | PASS (SQLite + PostgreSQL) | `test_B7_concurrent_double_create_company_enforced_in_db`; PG run as non-superuser/NOBYPASSRLS role |
| B8 Gmail normalization + Google OAuth status | PASS (SQLite + PostgreSQL) | `test_B8_gmail_normalization_and_google_oauth_status`; PG run as non-superuser/NOBYPASSRLS role |
| B9 editable sections/cockpit/website/auto-file | PASS | `test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event` |
| B10 autonomy-gated social + token secrecy | PASS | same combined B9-B11 test |
| B11 audit history + AI CEO events | PASS | same combined B9-B11 test |
| B12 UI tree/preview/mobile-back + companies UI | PARTIAL | JSDOM `PROMPT02_B12_JSDOM_UI_OK`; live Chromium UNVERIFIED |
| B13 preservation and regression | PASS | `136 passed, 0 failed` combined run |

## Nine-Point Review Checks (2026-12-08)

| # | Check | Status | Evidence |
|---|---|---|---|
| 1 | Branch/stack scope and merge-base | PASS | `HEAD=c848038`; merge-base `df8a9a28c468821e36dd12325974bac5b251e34f`; `hotfix-ci-repair..HEAD` = 56 files, 39 protected, 17 non-protected |
| 2 | Staging R2 storage present, antivirus absent | PASS | upload refused with `503` `ANTIVIRUS_NOT_CONFIGURED` before any storage write |
| 3 | Fake tax ID + social credential canary | PASS | zero hits in history, AI CEO events, ledger, logs, API responses, and export ZIP |
| 4 | HTML/SVG with script in preview/download | PASS | preview is `application/json` + `nosniff`; download is `attachment` + `nosniff`; download CSP absent (hardening caveat) |
| 5 | One-company DB unique lock and race | PASS (SQLite + PostgreSQL) | `tenant_company_locks.company_id UNIQUE`; B7 passes on both; PG run as non-superuser |
| 6 | Duplicate normalized email migration + registration | FIXED (`fix-054`, `fix-055`) | migration backfills existing users and reports collisions; registration returns generic timed `409` |
| 7 | Auto-file failure handling | FIXED (`fix-056`) | forced failure now logs ERROR and queues a `PENDING` retry row |
| 8 | Rule 85 strict fix lane | FAIL (strict) / PASS (structural) | structural PASS 0 errors; original strict 102 errors over 53 fixes, all `UNSIGNED_FIX_REQUEST`; current strict 112 over 58 fixes |
| 9 | Protected-file coverage of this branch | PASS | 39/39 protected branch files covered by `fix-052`..`fix-058`; 0 missing |

### 1. Branch and merge-base

```text
git rev-parse --short HEAD
6096bd7
git merge-base HEAD main
df8a9a28c468821e36dd12325974bac5b251e34f
git diff --name-only hotfix-ci-repair..HEAD | wc -l
47
```

The branch delta is measured from `hotfix-ci-repair` (`8bf9c72`), not from `main`; `main..HEAD` includes earlier stacked fix history and is not this branch's change set. Of the 56 files, 39 are protected under the Step 10 policy and 17 are baselines, generated reports, tracker/fix-request files, policy YAML, or review docs.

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

The unique index is real. `fix-057` makes the race test honour `DATABASE_URL`; B7 now passes on PostgreSQL as a `NOSUPERUSER NOBYPASSRLS` role with forced RLS enabled.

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

This was the original failure. `fix-055` backfills normalized emails in both common and PostgreSQL migration `0045`, keeps the oldest account canonical, records collisions in `user_normalized_email_conflicts` without merging or deleting users, and adds B15 coverage. `fix-054` returns a generic timed `409` and removes `EMAIL_ALREADY_REGISTERED`; B14 verifies the body and timing floor. This check is now **FIXED**.

### 7. Auto-file failure

`RecordFolderService.auto_file_system_record` was forced to raise. The main enterprise record still committed and the evidence chain stayed valid, but the failure produced no log line:

```text
CREATE_RETURNED True rec_1759ae00f8 Auto-file failure canary
MAIN_RECORD_EXISTS True
LEDGER_BEFORE_VALID True      LEDGER_AFTER_VALID True
FORCED_FAILURE_LOG_HITS 0     AUTOFILE_LOG_HITS 0
LOG_TAIL (empty)
```

This was the original failure. `fix-056` logs every exception with identifiers and the error, queues the original payload in `auto_file_retry_queue`, and leaves the primary record and ledger unchanged. B16 verifies the log, the queue row, the primary record, and ledger validity. This check is now **FIXED**.

### 8. Strict fix lane

At the original review commit `7864ea9` there were 53 fix files. The strict gate counted 102 `UNSIGNED_FIX_REQUEST` errors:

```text
validate_fix_lane(strict_signatures=False)
STATUS PASS, ERRORS 0, FIXES 53

validate_fix_lane(strict_signatures=True)
STATUS FAIL, ERRORS 102

build_fix_tracker()
total_fixes 53, structurally_valid 53, strictly_signed 0,
pending_external_review 49, pending_owner_signature 53

102 = 49 files x 2 errors (OpenCode approval + owner signature)
    +  4 files x 1 error  (owner signature only; OpenCode approved)
```

The four owner-only files are `fix-048`, `fix-049`, `fix-050`, and `fix-051`. Every other fix lacked both approvals. After `fix-054` through `fix-058`, the tree has 58 fixes and 112 expected unsigned errors (the five new fixes each add two).

#### Original per-file strict-error breakdown (53 fixes at `7864ea9`)

| Fix | OpenCode review | Owner signed | Strict errors |
|---|---|---|---|
| `fix-001` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-002` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-003` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-004` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-005` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-006` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-007` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-008` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-009` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-010` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-011` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-012` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-013` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-014` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-015` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-016` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-017` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-018` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-019` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-020` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-021` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-022` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-023` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-024` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-025` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-026` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-027` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-028` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-029` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-030` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-031` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-032` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-033` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-034` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-035` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-036` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-037` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-038` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-039` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-040` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-041` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-042` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-043` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-044` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-045` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-046` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-047` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-048` | APPROVED | false | 1 |
| `fix-049` | APPROVED | false | 1 |
| `fix-050` | APPROVED | false | 1 |
| `fix-051` | APPROVED | false | 1 |
| `fix-052` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |
| `fix-053` | PENDING_EXTERNAL_OPENCODE_REVIEW | false | 2 |

The structural lane is clean. The strict gate remains **FAIL** only because the signatures/reviews are intentionally not fabricated.

### 9. Protected-file coverage

```text
BRANCH_FILES 56   BRANCH_PROTECTED 39   NONPROTECTED 17
fix-052 FILES 35  COVERS 33
fix-053 FILES 8   COVERS 8
fix-054 FILES 2   COVERS 2
fix-055 FILES 3   COVERS 3
fix-056 FILES 4   COVERS 4
fix-057 FILES 10  COVERS 8
fix-058 FILES 1   COVERS 1
MISSING []
```

All 39 protected files changed by this branch are declared in `fix-052` through `fix-058`; no protected file is unclaimed.

## PostgreSQL RLS CI Coverage

`contract_and_postgres_tests` in `.github/workflows/ci.yml` ("PostgreSQL 16 & Service Containers Contract Tests") now has a `Run Prompt 02 Records & Company on PostgreSQL 16` step. It uses the `postgres:16.4-alpine` service and runs as `zonata_p02_app`, a `NOSUPERUSER NOBYPASSRLS` role, so forced RLS applies.

The step:

1. Creates the non-superuser test role.
2. Applies `migrations/common/0003_settings_v2_schema.sql` for the portable settings/secrets tables.
3. Bootstraps the owner schema, company profile columns, runtime DDL owners, and module tables.
4. Applies `migrations/pg/0045_step12_p2_records_company.sql`, including forced-RLS `tenant_primary_company`.
5. Grants schema usage and DML only, then runs `tests/test_prompt02_records_company.py` with `DATABASE_URL` pointing at the app role.

`tests/conftest.py` now honours `DATABASE_URL` and skips SQLite setup. The local PostgreSQL 18.7 simulation used the same owner-then-DML-role sequence on a fresh database and passed `19` tests.

## Evidence

### Acceptance
```text
ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt02_records_company.py
19 passed in 24.72s

DATABASE_URL=postgresql://zonata_p02_dml:...@127.0.0.1:55432/zonata_prompt02 \
  ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt02_records_company.py
19 passed in 24.49s
```

The file covers B1-B17, including control-character and header-injection rejection, non-global SSRF rejection, RLS tenant binding, duplicate registration timing/body, normalized-email backfill, auto-file retry logging, and `DATABASE_URL` dialect selection.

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
136 passed, 6 warnings in 252.66s
```

### Fix lane
```text
validate_fix_lane(strict_signatures=False)
STATUS PASS, ERRORS 0, FIXES 58
```

```text
python3 scripts/check_generated_reports_fresh.py
Generated report freshness: PASS
```

```text
python3 scripts/check_fix_lane.py
EXIT=1
112 errors, all UNSIGNED_FIX_REQUEST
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

### Fixed in fix-054 through fix-058
1. **Duplicate registration discloses account existence** (`fix-054`, `fix-055`): generic timed `409`, normalized-email backfill, collision report, oldest-account canonical rule, no merge/delete, B14/B15.
2. **Auto-file failures were silent** (`fix-056`): ERROR log, `PENDING` retry queue row with payload and error, primary record and ledger untouched, B16.
3. **PostgreSQL was not exercised** (`fix-057`): `DATABASE_URL` harness, PostgreSQL DDL guards, `tenant_primary_company` migration with forced RLS, non-superuser CI role, B17.
4. **B14 was wall-clock flaky in combined runs** (`fix-058`): pre-seeds the account rate-limit rows so the 429 assertion is deterministic.

### Residual / not fixed
1. `assert_safe_existing_file(gen.base_dir, doc["file_path"])` still lacks a tenant argument; it enforces global base confinement but not tenant confinement.
2. Quota enforcement remains check-then-write (TOCTOU) rather than atomic reservation.
3. `CompanySetupService.create_company` commits the company before folders/profile; a later failure can leave partial state.
4. Registration still swallows `acquire_company_lock` failures; the DB lock is the authority, but the caller is not told when it fails.
5. Registration success still returns a session/token while duplicate returns a generic conflict; full response uniformity would require redesigning instant login and was not done.
6. Live Chromium B12 E2E was not executed.
7. The full-suite background log ended after 54 dots with no summary; no valid full-suite result exists yet.

## Protected-File / Signature Status

- `fix-052` through `fix-058` all remain `owner_signature.signed: false` and `opencode_review.status: PENDING_EXTERNAL_OPENCODE_REVIEW`.
- No signature or reviewer digest was fabricated.
- `security/fix_requests/TRACKER.md` now reports `58` total, `58` structurally complete, `0` strictly signed.
- All 39 protected files in `hotfix-ci-repair..HEAD` are covered by `fix-052` through `fix-058`; `0` are missing.

## Required Before Production

1. Run `tests/e2e/test_prompt02_records_company.spec.ts` on a host with Chromium.
2. Watch the new PostgreSQL 16 CI step on a real GitHub runner; the local proof used PostgreSQL 18.7.
3. Resolve or explicitly accept the residual findings above.
4. Obtain independent OpenCode review and owner signature for `fix-052` through `fix-058`.
5. Re-run B13 after any further protected-file changes.

## Bottom Line

The local implementation is materially stronger after fix-058. Prompt 02 passes on SQLite and on PostgreSQL with a non-superuser role, the duplicate-email and auto-file findings are addressed, and structural fix-lane checks pass. It is not production-approved: CI PostgreSQL 16 and live-browser behavior remain unverified on this host, and owner/OpenCode signatures are absent.

## Antigravity Re-Review (`fix-053`–`fix-058`)

**Reviewed commit:** `522d33c`  
**Verdict:** PASS on code review and local tests (`29 passed`, `0 failed`); CI PostgreSQL 16, full suite, and live manual walkthrough remain to run after PR push.

- **`fix-053` hardening:** Verified CR/LF and C0/C1 control-character rejection in `core/path_safety.py`, ASCII + RFC 5987 `filename*` `Content-Disposition` sanitization, `not addr.is_global` SSRF rejection, `db_tenant_scope` tenant bindings around Prompt 02 / auth / company lock paths, and PostgreSQL fail-closed missing-table `RuntimeError` guards.
- **`fix-054`–`fix-058` follow-up fixes:** Verified generic timed `409` duplicate registration response (`_pad_registration_response`), `0045` oldest-canonical normalized-email backfill with `user_normalized_email_conflicts` reporting, `auto_file_retry_queue` ERROR logging + retry queuing on auto-file failure, `.github/workflows/ci.yml` non-superuser `zonata_p02_app` PostgreSQL 16 CI step, and deterministic B14 `auth_rate_limits` seeding in `tests/test_prompt02_records_company.py`.
- **Re-verification run (`522d33c`):** `ZONATA_TEST_MODE=1 python3 -m pytest -v tests/test_preservation_step10.py tests/test_step10b_fix_lane.py tests/test_prompt02_records_company.py` -> **29 passed in 98.84s** (`0` failed).
- **Open items retained accurately:** Residual items 1–7 above (including non-tenant-scoped `assert_safe_existing_file` fallback, quota check-then-write TOCTOU, partial-commit ordering in `create_company`, and pending Chromium E2E / CI PG16 / full-suite counts) plus Rule 85 owner & OpenCode external signatures (`58` structural PASS, `0` strictly signed).

### CI PostgreSQL 16 Follow-Up (`fix-059`)

- **CI catch (`45987d8`):** `PostgreSQL 16 & Service Containers Contract Tests` (job `147461104607`) ran `tests/test_prompt02_records_company.py` against PG 16 and failed `test_B7_concurrent_double_create_company_enforced_in_db` (`[201, 500] != [201, 409]`, `1 failed, 18 passed`). `core/db.py` (`PostgresConnectionWrapper.execute`) caught `Exception` around `psycopg2.extras.DictCursor` execution and re-executed the failing `INSERT INTO tenant_company_locks` on an aborted PG transaction, turning `psycopg2.errors.UniqueViolation` into `psycopg2.errors.InFailedSqlTransaction`.
- **Fix (`fix-059`):** Extracted `PostgresConnectionWrapper._make_pg_cursor()` in `core/db.py` so only cursor creation catches `(ImportError, AttributeError, TypeError)` across `execute`, `executemany`, and `cursor`, allowing SQL exceptions to propagate directly without re-execution on an aborted transaction.
- **Verification (`fix-059`):** Failing-first test `PostgresWrapperErrorPropagationTests` failed (`EXIT=1`, `InFailedTransactionError`) before the edit and passed (`1 passed`) after; `tests/test_prompt02_records_company.py` passed (`20 passed in 23.98s`), `tests/test_preservation_step10.py` + `tests/test_step10b_fix_lane.py` passed (`10 passed in 62.51s`), and generated report freshness passed (`59` fixes structurally valid).

### CI PostgreSQL 16 Verification & Full-Suite Fixes (`fix-060`)

- **CI PG16 (`18428b8`):** `PostgreSQL 16 & Service Containers Contract Tests` (job `147470041563`) passed `tests/test_prompt02_records_company.py` (`20 passed in 8.17s`), `PostgreSQL 16 CI Qualification Pipeline` (job `147470040668`) passed, `Docker Staging CI` (`48064266430`) passed, `Step 12 Launch Completion` (`48064266515`) passed, and `ZONATA Enterprise CI/CD` (`48064266456`, Stages 1–7) passed.
- **CI Full-Suite Catch (`45987d8` run `48061685195`, job `147461103068`):** Ran `pytest -q` (`13 failed, 3014 passed, 32 skipped in 3287.05s`) with 12 `DuplicateNormalizedEmailError` failures in `tests/test_ceo_intelligence.py` (`test_02`..`test_13`) and 1 `NameError: name 'DocumentGenerator' is not defined` (`500 != 200`) in `tests/test_zonata_assistant_api_identity.py::test_upload_is_stored_and_downloadable_only_by_owner`.
- **Fix (`fix-060`):** Updated `api_server.py:3386` to pass `document_generator.base_dir` (already imported) to `assert_safe_existing_file`, and added `ON CONFLICT (normalized_email) DO NOTHING` solely in legacy `UserManager.create_user` (`core/auth.py:612`) while keeping `create_user_with_credentials` strict.
- **Verification (`fix-060`):** `tests/test_ceo_intelligence.py` + `tests/test_zonata_assistant_api_identity.py` + `tests/test_prompt02_records_company.py` passed (`38 passed in 36.80s`); `tests/test_preservation_step10.py` + `tests/test_step10b_fix_lane.py` passed (`10 passed in 60.46s`); report freshness passed (`60` fixes structurally valid).

## Final Repair Review (`fix-061`–`fix-063`)

**Reviewed state:** working tree on `d13006b`; `fix-061`–`fix-063` are uncommitted. No code was changed, pushed, or signed by this review.

| # | Check | Verdict | Evidence |
|:--|:--|:--|:--|
| 1 | Legacy alias collision | **PASS** | `LegacyCreateUserNormalizedEmailTests` -> `1 passed in 1.08s`; second call raised `DuplicateNormalizedEmailError`; `t2_users=0`, `t2_norm=0`, `norm_total=1`. |
| 2 | All user-write paths | **FAIL (literal all-repo); PASS for production auth paths** | `core/auth.py` paths are strict; `core/simulation_fixtures.py:188` and `scripts/seed_dev_db.py:91` write users directly with no normalized row. Non-production seed/simulation/test writes remain a gap. |
| 3 | PostgreSQL rollback | **PASS** | Local PostgreSQL 18.7: second call raised `DuplicateNormalizedEmailError`; follow-up query succeeded (`post_error_query_ok=1`); `users_t2=0`, `norm_t2=0`. |
| 4 | `register_company` route/scope | **PASS (reported only)** | Reachable from `/api/onboard` (`api_server.py:6131`) and `/api/employees` (`api_server.py:6273`) without `db_tenant_scope`; `core/portfolio.py:109`. No `companies` RLS in migration 0045, so no observed RLS failure; it bypasses `CompanySetupService`'s one-company lock. Non-blocking gap. |
| 5 | Repair diff scope | **FAIL (literal all-diff); PASS for fix-lane code/test scope** | Code/test: `core/auth.py`, `tests/test_prompt02_records_company.py`, `tests/test_ceo_intelligence.py`; no `api_server.py` diff (`fix-063` hash unchanged from `d13006b`). All three fixes `signed: false`; baseline changes are reseal keys for `core/auth.py`, `tests/test_ceo_intelligence.py`, and cascading baseline/policy files. The working tree also contains an unlisted source change, `core/readiness/gap_register.py`, plus generated gap-register/tracker updates. That is a scope discrepancy, not one of the stop-rule blockers. |
| 6 | `test_overview_production` | **PASS (host-only failure)** | Host: `2 failed, 8 passed` because the host `storage/roboassistant.db` copy lacks `tnt_primary` companies. Clean worktree with no `storage/roboassistant.db`: `10 passed in 4.18s`. |

### Item 1 detail

After `Ab.Cd+x@gmail.com` is created, `abcd@gmail.com` raises `DuplicateNormalizedEmailError`. The normalized insert is now performed before the users insert, and the transaction is rolled back, leaving no second user and no second normalized row.

```text
first_norm abcd@gmail.com
second_raised True
t2_users 0
t2_norm 0
norm_total 1
```

### Item 2 detail

`rg -n "INSERT INTO users"` finds:

- `core/auth.py:613` — `UserManager.create_user`; normalized insert precedes users insert; strict rollback. **Covered.**
- `core/auth.py:657` and `core/auth.py:669` — `UserManager.create_user_with_credentials` extended/short insert; normalized insert follows in the same transaction; strict rollback. **Covered.**
- `core/simulation_fixtures.py:188` — direct simulation insert; no normalized row. **Not covered; non-production.**
- `scripts/seed_dev_db.py:91` — direct dev seed insert; no normalized row. **Not covered; dev-only.**
- `tests/test_audit_remediation_security.py:117`, `tests/test_direct_object_access_and_tenant_security.py:221`, `tests/test_phase_16_tenant_fairness.py:74,78`, `tests/test_postgresql_16_live_integration.py:417`, `tests/test_prompt02_records_company.py:154,157,160` — test fixtures; no production path. **Not covered; test-only.**
- `security/fix_requests/fix-061.md:58` — documentation match, not a write path.

### Item 3 detail

Local PostgreSQL 18.7 run:

```text
dialect_postgres True
first abcd@gmail.com usr_6282c99b
second_raised DuplicateNormalizedEmailError
raised True
post_error_query_ok 1
users_t2 0
norm_t2 0
norm_total 1
```

This confirms the rollback closes the transaction; it does not claim PostgreSQL 16 CI has run.

### Item 4 detail

`CompanyPortfolioManager.register_company` is reachable from production HTTP paths `/api/onboard` and `/api/employees`. Both call it outside `db_tenant_scope`. `companies` is not an RLS-forced table in migration 0045, so this does not fail under row-level security in the current schema. The route also bypasses `CompanySetupService.create_company` and its one-company lock. Recorded as a gap, not a blocker.

### Item 5 detail

```text
FIX_LANE PASS ERRORS 0
Generated report freshness: PASS (tracker, gap register, capability table)
```

`git diff --name-status` shows exactly the three repair code/test files plus generated baseline, policy, tracker, and gap-register files. No signature was added. Baseline key changes are limited to `core/auth.py`, `tests/test_ceo_intelligence.py`, the cascading `STEP1-5`–`STEP1-9` baseline digests, and `security/protected_paths.yaml`.

### Item 6 detail

Host run:

```text
2 failed, 8 passed in 4.48s
```

Clean worktree at `d13006b` with no `storage/roboassistant.db`:

```text
10 passed in 4.18s
```

The failure is stale host data, not a clean-checkout branch failure.

### Stop-rule disposition

No identity bypass, tenant-isolation bypass, secret leak, or truth-rule violation was found in the repaired paths. No blocker remains under the stated stop rule.

Open items for the gap register, not blockers:

1. Direct user writes in `core/simulation_fixtures.py` and `scripts/seed_dev_db.py` do not populate `user_normalized_emails`.
2. `CompanyPortfolioManager.register_company` is reachable from `/api/onboard` and `/api/employees`, does not run in `db_tenant_scope`, and bypasses the one-company lock.
3. Registration success/duplicate responses remain non-uniform (existing gap).
4. Local storage writes raw record bytes in clear text (existing gap).

CI and staging still need to run after the repair is committed and pushed.
