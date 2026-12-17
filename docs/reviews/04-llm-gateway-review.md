# Prompt 04 — LLM Gateway Review (Post-Remediation)

**Reviewer:** opencode (independent review)
**Date:** 2026-12-17
**Branch:** `llm-gateway`
**Reviewed commit:** `2cdf4bcf4c57ddbe4cc7cde9e4365821b9c2af27`
**Base:** `main` at `e8ba70a`
**Fix requests:** `fix-075` + `fix-077` (both unsigned)

## Overall verdict

**PASS on local SQLite/UI/build/freshness checks — PostgreSQL 16 CI execution remains UNVERIFIED locally.**

The Antigravity remediation resolves the blockers recorded in the earlier review of `d8d4bc5`:

- PostgreSQL migrations now add `tenant_id`, enable/force RLS, and define tenant isolation
  policies across the 0047 tables plus `llm_usage_ledger`.
- Rate limiting and queue/catalogue operations run inside `tenant_scope`; SQLite uses
  `BEGIN IMMEDIATE` and PostgreSQL uses `ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`.
- Catalogue sync uses the shared IP-pinned SSRF-safe client, Settings V2 base URLs, and
  Owner/Global Admin RBAC for base-URL overrides.
- Settings UI now reads `ai_model_cost_mode`, `retired_models.length`, and the
  enforcement-report summary correctly.
- The Prompt 04 suite now covers the SSRF/RBAC/config path, rate-limit concurrency and
  fake-clock rollover, and PostgreSQL forced-RLS isolation.

### Fixes applied during this review pass

1. Updated `fix-077` post hashes for the two uncommitted Antigravity follow-up edits
   (`.github/workflows/ci.yml`, `tests/test_prompt04_llm_gateway.py`).
2. Fixed a Gemini API-key exposure path: catalogue sync now sends the key in the
   `x-goog-api-key` header instead of a query string, avoiding credentials in URLs and
   error text.
3. Hardened the shared pinned HTTP redirect handling to strip `Authorization`,
   `x-api-key`, `x-goog-api-key`, and `Cookie` headers on cross-origin redirects.
4. Regenerated `security/fix_requests/TRACKER.md` to restore generated-report freshness.

## Verification evidence

```text
ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt04_llm_gateway.py
# 12 passed, 1 skipped in 127.66s (exit 0)

ZONATA_TEST_MODE=1 python3 -m pytest -q tests/test_prompt03_settings_control_centre.py
# 11 passed in 69.88s (exit 0)

ZONATA_TEST_MODE=1 python3 -m pytest -q \
  tests/test_prompt03b_settings_repairs_and_control.py \
  tests/test_settings_coverage_ratchet.py \
  tests/test_fix074_settings_truth_and_export.py \
  tests/test_ui_shell_smoke.py
# 14 passed in 55.95s (exit 0)

python3 scripts/check_generated_reports_fresh.py
# PASS (tracker, gap register, capability table)

python3 scripts/check_fix_lane.py
# structural_errors: [] for all 77 fix requests; structural_valid: 77
# exit 1 only because unsigned fixes await review/owner signatures
```

## Remaining limitations

- `tests/test_prompt04_llm_gateway.py::...::test_12_pg16_forced_rls_isolates_all_0047_and_usage_tables`
  is skipped on SQLite and runs only in the PostgreSQL 16 CI job. The local environment
  did not run a live PostgreSQL 16 instance in this pass, so that row is recorded as
  `CI_TARGET / UNVERIFIED locally`, not a confirmed live-host pass.
- Live OpenRouter staging checks (B1–B3) remain `UNVERIFIED_ON_REAL_HOST`.
- `fix-075` and `fix-077` remain unsigned pending independent review digest and owner
  signature; no signing, merge, or push was performed.
