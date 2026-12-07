# Prompt 01 Hotfix — OpenCode Supervisor Review

- **Branch:** `hotfix-verification-6dec` (base `main` at `df8a9a2`, Antigravity commit `e4fbe0e`)
- **Reviewer:** OpenCode supervisor (independent re-run, not the owner)
- **Date:** 2026-12-06
- **Verdict:** PASS after two remediations (session-table export leak; test settings isolation)
- **Owner signature:** NOT PROVIDED; launch gate remains `NOT_READY`; no GO emitted.

## Acceptance Re-run (independent)

| Item | Result | Evidence |
|---|---|---|
| A1 `GET /api/connectors` 200 JSON | PASS | `tests/test_prompt01_hotfix.py::test_a1...` |
| A2 models default `NOT_CONFIGURED` + CEO does not fabricate | PASS | `test_a2...` |
| A3 standalone ZIP export (`manifest.json`, `SHA256SUMS`, `tables/`, `records/`) | PASS | `test_a3_and_a4...` |
| A4 cross-tenant export refusal + no company deletion | PASS | `test_a3_and_a4...` |
| A5 Records/Owner menu + standalone export decoupled from delete | PARTIAL | Node/DOM assertion PASS; Playwright spec added but Chromium unavailable in Termux (`UNVERIFIED_ON_REAL_HOST`) |
| A7 `/internal/tick` daily improvement once per `(day, tenant)` | PASS | `test_a7...` |
| A9 every menu GET endpoint returns no 5xx/429 | PASS | `test_a9...` (110 routes across rotated tenants) |
| A6/A8/A10 surrounding behavior (deletion export, company build, models) | PASS | `tests/test_company_deletion_export.py`, `tests/test_company_build_workflow.py`, `tests/test_step12_p2_models.py` |

Commands run on 2026-12-06:

```text
python3 -m pytest tests/test_prompt01_hotfix.py -v
# 6 passed

python3 -m pytest tests/test_company_build_workflow.py tests/test_final_p2_tick.py \
  tests/test_final_p8_daily.py tests/test_step12_p2_models.py \
  tests/test_company_deletion_export.py tests/test_company_setup.py \
  tests/test_final_p7_owner_api.py tests/test_preservation_step10.py \
  tests/test_step10b_fix_lane.py -q
# 107 passed

python3 scripts/check_generated_reports_fresh.py   # PASS
python3 scripts/anti_bypass_linter.py              # PASS
python3 scripts/anti_evasion_linter.py             # PASS
```

## Finding F1 — Session state exported (HIGH, fixed)

- **Observation:** `_EXCLUDED_EXPORT_TABLES` did not exclude several tenant-scoped
  session/webhook tables. A seeded `browser_sessions` row appeared as
  `tables/browser_sessions.json` and its `tabs_json` / `auth_state` values were
  present in the ZIP, contradicting the handoff claim that session/cookie/token
  tables are excluded.
- **Reproduction:** isolated real HTTP export against a seeded
  `browser_sessions` row containing marker secrets; markers were present in the
  downloaded archive.
- **Remediation:** added `active_sessions`, `adk_sessions`,
  `agent_execution_sessions`, `auth_revoked_tokens`, `auth_webauthn_challenges`,
  `billing_webhook_events`, `browser_sessions`, `connector_handoff_sessions`,
  `coworker_supervision_sessions`, `credential_handles`, `hermes_sessions`,
  `host_sessions`, `multimodal_execution_sessions`, `nango_webhooks`,
  `remote_view_sessions`, `stateful_conversation_sessions`, `voice_sessions`,
  `webhook_deliveries`, and `zonata_discovery_sessions` to the export exclusion
  list.
- **Regression:** `tests/test_prompt01_hotfix.py` now seeds a browser session with
  marker values and asserts the table and markers are absent from the ZIP. The
  adversarial reproduction now passes.

## Finding F2 — Test wrote a secret into tracked storage (HIGH, fixed)

- **Observation:** `test_a3_and_a4` called `SettingsService.update_single_setting`
  without redirecting `ZONATA_SETTINGS_PATH`, so the test value
  `zonata_dev_secret_987654` was written into the tracked
  `storage/enterprise_settings.json`. This both dirtied a protected file (fix-lane
  failure) and put a test secret into the repository working tree.
- **Remediation:** the suite now sets `ZONATA_SETTINGS_PATH` to its temporary
  directory (and restores the environment in teardown). The tracked settings file
  was restored to `HEAD`; a full test run leaves the worktree clean apart from the
  intended source/test/doc edits.

## Residual Limitations

- A5 real-browser click path is unverified on this host; CI/browser runner or
  owner manual check is still required.
- No Render/Neon deployment, 7-day soak, disaster-recovery run, or EV-01…EV-12
  evidence was produced by this review.
- This review does not sign `fix-048` on the owner's behalf and does not emit GO.

## Signature and export secret scan (OpenCode)

- Scanned all `49` Rule 85 fix requests: **0** have `owner_signature.signed: true`.
- Scanned `docs/` and `security/` for `signed: true` / non-null 64-hex `signature_digest`: **0** hits.
- Signature files (`.sig`, `.asc`, `.gpg`) in the repository: **0**.
- Export check: the standalone ZIP test asserts the owner password, `"password_hash"`, secret markers, and auth/browser session tables are absent; `core/company_setup/export.py` scrubs keys matching password/secret/salt/hash/token/credential markers.
- This confirms no owner signature is present in the reviewed tree. It does not prove no signature exists outside the repository; the launch gate remains `NOT_READY`.
