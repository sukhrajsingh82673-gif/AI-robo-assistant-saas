# Prompt 04 — LLM Gateway Review

**Reviewer:** opencode (independent review)
**Date:** 2026-12-16
**Branch:** `llm-gateway`
**Commit reviewed:** `d8d4bc518789dd26a3a4c082c92f6ed5ad7c3693`
**Base:** `main` / `origin/main` at `1a09b9b`
**Fix request in branch:** `security/fix_requests/fix-075.md` (unsigned, 30 protected files)

## Overall verdict

**FAIL — not ready to merge/sign until the blockers below are resolved.**

The SQLite test suite, UI build, and generator freshness checks pass. The branch also
satisfies the protected-file pre/post hash contract for `fix-075`. However:

- The claimed PostgreSQL 16 mapping is not verified and the new CI PostgreSQL job
  will fail on the existing Prompt 04 test suite because the test constructs an
  independent SQLite connection while PostgreSQL mode is active.
- `llm_deferred_queue` operations omit tenant-scope context and fail under the
  forced RLS enabled by migration `0047`.
- Catalogue sync accepts arbitrary base URLs without the endpoint policy check and
  does not use the configured provider base URLs.
- Settings UI reports a non-existent `retired_count` field and reads the wrong
  free-only setting key.

No code or test changes were made during this review pass. Repair is deferred until
the fix-number collision with `fix-076` (Job A on `main`) is resolved and the
PostgreSQL test/CI gap can be dispositioned without editing tests.

## 13-item checklist

| # | Area | Verdict | Summary |
|---|------|---------|---------|
| 1 | Scope, protected hashes, branch hygiene | PASS | `fix-075` matches disk for all 30 protected files; branch contains the expected gateway/UI/settings changes. |
| 2 | Deleted/retired modules and single routing authority | PASS | Active CEO conversation routes through `llm_gateway`; legacy routers remain importable only as retired/compatibility modules. |
| 3 | Rate limiter | PASS (SQLite) | D5 verifies 25 requests → 20 sent / 5 queued and drain; passes three runs. PostgreSQL path has separate RLS failure in item 6. |
| 4 | No paid fallback | PASS | Paid-model guards and tests pass; free-only mode cannot fall back to a paid model in the tested paths. Residual: `is_paid_model` is heuristic, not an exhaustive provider price catalogue. |
| 5 | Data rule / evidence | PASS | D6 and gateway evidence tests pass; refusal and data-access decisions are recorded with evidence. |
| 6 | Deferred queue on PostgreSQL | **FAIL** | `enqueue_deferred_chat` / `drain_deferred_queue` use no `tenant_scope`; forced RLS rejects inserts and hides rows. |
| 7 | Secret handling | PASS | D8 and redaction tests pass; no secret values are logged or returned. Residual: provider diagnostics must keep query-string credentials redacted. |
| 8 | 429 handling | PASS | D4 and reset-at / retry tests pass, including missing `reset_at`. |
| 9 | Typed output repair | PASS | D7 verifies malformed typed output is repaired once then rejected with 422 if still invalid. |
| 10 | Catalogue sync and security | **FAIL** | `_fetch_json` accepts caller-supplied `base_url` without `validate_endpoint_policy` (SSRF risk); sync uses env/default endpoints instead of Settings V2 provider base URLs. |
| 11 | Settings honesty and UI | **FAIL** | `web/ura_settings.js` reads `res.retired_count` (API returns `retired_models`) and checks `ai_free_only_mode` instead of `ai_model_cost_mode`. |
| 12 | PostgreSQL 16 mapping | **FAIL / UNVERIFIED** | Migration `0047` applies on local PostgreSQL 18.7, but CI's PostgreSQL 16 Prompt 04 run is incompatible with the current test (see below); RLS queue bug also remains. |
| 13 | Regression and build checks | PASS (local SQLite) | Prompt 04 9 passed ×3; related groups passed; UI build and report freshness pass. Preservation is blocked only by pre-existing `main` Dependabot coverage (`fix-076` on Job A). |

## Evidence and commands

### 1. Protected-file / branch verification

- Checked all 30 files listed in `security/fix_requests/fix-075.md` against `main`
  pre-hashes and post-hashes on disk: **0 issues**.
- `git rev-parse HEAD` → `d8d4bc518789dd26a3a4c082c92f6ed5ad7c3693`.
- `git diff --stat main..HEAD` → 32 files changed, including gateway modules,
  `web/ura_settings.js`, Prompt 04 tests, and the long-term memory doc.

### 2–11. Prompt 04 and related suites

```text
ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt04_llm_gateway.py
# run 1: 9 passed in 46.96s
# run 2: 9 passed in 42.31s
# run 3: 9 passed in 45.08s

ZONATA_TEST_MODE=1 python3 -m pytest -q \
  tests/test_prompt03*.py tests/test_prompt03b*.py \
  tests/test_prompt03c_ratchet.py tests/test_settings*.py ...
# 24 passed in 83.20s

ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt02_records_company.py
# 25 passed in 47.40s

ZONATA_TEST_MODE=1 python3 -m pytest -q \
  tests/test_llm_gateway.py tests/test_step11_p2_brain_factory.py \
  tests/test_step12_p2_models.py tests/test_eval_harness.py
# 27 passed in 8.72s

ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_ui_shell_smoke.py
# 1 passed in 38.21s

npm run build
# exit 0

python3 scripts/check_generated_reports_fresh.py
# PASS
```

### 6. PostgreSQL forced-RLS evidence

Using a local PostgreSQL 18.7 cluster with migration
`migrations/pg/0047_step12_p4_llm_gateway.sql` applied and an application role
without `BYPASSRLS`:

```text
insert into llm_deferred_queue (...) values (...);
ERROR: new row violates row-level security policy for table "llm_deferred_queue"
```

Direct queue operations without `tenant_scope` fail; `drain_deferred_queue` returns
no rows for the same reason. The internal tick endpoint calls drain without a
tenant scope, and Prompt 04's D5 path relies on empty request context, so the
SQLite success does not transfer to PostgreSQL.

### 10. Catalogue findings

- `core/llm/catalogue_sync.py::_fetch_json` performs the HTTP request directly.
- `/api/llm/catalogue/sync` passes caller input through without
  `validate_endpoint_policy`.
- Sync builds base URLs from environment/default provider configuration rather
  than the Settings V2 keys (`ai_openrouter_base_url`, etc.).

### 11. UI findings

- `web/ura_settings.js` reads `res.retired_count`; the API returns
  `retired_models` (an array), so the retired count is always displayed as 0.
- The model picker checks `cc.byKey.ai_free_only_mode`; the persisted setting key
  is `ai_model_cost_mode`, so the free-only filter is not applied.

### 12. PostgreSQL CI incompatibility

`.github/workflows/ci.yml` (Prompt 04 PostgreSQL job) sets
`ZONATA_DB_DIALECT=postgresql` and `DATABASE_URL`, then runs
`pytest -q tests/test_prompt04_llm_gateway.py`.

`core/db.py::_db_dialect()` selects PostgreSQL when `ZONATA_DB_DIALECT=postgresql`
even when `ZONATA_DB_PATH` is set, but the test's D5 test
(`test_08_d5_rate_limiter_25_requests_20_sent_5_queued_and_drained_by_tick`)
creates a direct `sqlite3.connect(self.db_path)` connection and updates
`llm_rate_limit_windows` directly. Under the PostgreSQL CI environment that SQLite
file has no tables, so the test fails instead of exercising PostgreSQL. Fixing
this requires changing the test (prohibited for this review pass) or redesigning
the test/CI split.

### 13. Preservation / fix-lane note

`tests/test_preservation_step10.py` and `tests/test_step10b_fix_lane.py` currently
show 3 failures due to pre-existing `main` Dependabot changes without a fix
request on this branch: `fix-023` (`Dockerfile`), `fix-049` (`package.json`,
`package-lock.json`), and missing coverage for `requirements.txt`. Job A's
`fix-076` commit addresses these on its own branch; this branch does not duplicate
that change set to avoid conflicting fix requests.

## Blocker disposition

| Blocker | Why not repaired here |
|---------|------------------------|
| PostgreSQL RLS queue operations | Requires protected code change and a new fix request/reseal; must be coordinated with the Prompt 04 PostgreSQL CI/test disposition. |
| PostgreSQL 16 test/CI incompatibility | The existing test cannot run under the PostgreSQL dialect; repairing it would require editing tests or weakening the PostgreSQL claim, both prohibited in this pass. |
| Catalogue SSRF / configured base URL | Protected code change; needs a new unsigned fix request with pre/post hashes and reseal (after resolving the Job A `fix-076` ID collision). |
| Settings UI truth bugs | Protected UI change; same fix-request/reseal dependency. |

## Recommendation

Do not merge or sign `fix-075` as-is. Create a follow-up unsigned fix request on
this branch (use the next non-conflicting ID after Job A's `fix-076` is resolved)
covering the RLS tenant-scope fix, catalogue endpoint policy/configuration wiring,
UI field/key fixes, and a gap-register disposition for the PostgreSQL test/CI
constraint. Re-run Prompt 04 on SQLite and a real PostgreSQL RLS smoke path, then
reseal baselines once.
