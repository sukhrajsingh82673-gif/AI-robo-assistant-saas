# Step 11 Phase 3 — Hands and the Co-worker — Builder Handoff

- **Role:** BUILDER (`Antigravity`)
- **Branch:** `step11-operational-autonomy` (base Phase 2 commit `872b8e2`)
- **Date:** 2026-12-02
- **Rule 85 Fix Requests:**
  - `security/fix_requests/fix-014.md` (Core Hands: Browser F7 actions & per-tenant isolation, Vault/Cookie fail-closed encryption & allowlists, Terminal tenant isolation, Host consent/replay/install hardening)
  - `security/fix_requests/fix-015.md` (Co-worker & UI: Single floating `URAAssistant`, all-tool `cowork` permission gate, sourced memory + undo snapshots, RBAC & approval-verified Host/Terminal HTTP API routes)

---

## 1. Summary of Changes

1. **Browser Engine & F7 Closure (`core/ports/browser.py`, `core/browser/engine.py`, `docs/reports/STEP11_P3_BROWSER_EVALUATION.md`)**
   - Evaluated Playwright vs Browser Use in `docs/reports/STEP11_P3_BROWSER_EVALUATION.md`: adopted Playwright as lead browser engine and kept Browser Use isolated behind `BrowserPort`.
   - Closed **F7** by adding `SUBMIT`, `UPLOAD`, `OPEN_TAB`, `SWITCH_TAB`, and `CLOSE_TAB` on `BrowserActionType`, `BaseBrowserProvider`, `SandboxBrowserProvider`, `PlaywrightBrowserProvider`, and `GovernedBrowserEngine`.
   - Enforced strict per-`(tenant_id, company_id)` state & `BrowserContext` isolation across `SandboxBrowserProvider._states` and `PlaywrightBrowserProvider._contexts/_pages/_tabs`, scoped `switch_tab`/`close_tab` ownership checks, and dedicated single-worker thread execution (`ThreadPoolExecutor(max_workers=1)`) for Playwright sync API calls.
   - Enforced `KillSwitchMatrix` (`GLOBAL`/`TENANT`/`COMPANY`) fail-closed checks across `navigate`, `fill_credential`, `download`, `click`, `select_option`, `submit`, and `upload`.
   - Validated `fill_credential` origin binding against live `provider.current_url(tenant_id, company_id)` (never falling back to stale `self._current_url`), added `fill_credential_for_model` (`redact_return=True`), and blocked uploads of sensitive host/vault paths.
   - Invoked `ChallengeDetector.detect` in both `navigate` and `open_tab` (returning `PortStatus.FAILED` + `blocked_reason="VERIFICATION_CHALLENGE"` without any bypass/solver), and fixed `_create_challenge_handoff_item` to write real `human_inbox` columns inside `tenant_scope`.
   - Routed Playwright downloads through `BrowserDownloadPipeline` (Rule 32 ClamAV + executable block), hardened `evaluate_readonly` with `_READONLY_EVAL_RE`, and added `run_browser_worker_server` `__main__` health server for `docker/Dockerfile.browser-worker`.

2. **Origin-Bound Vault & Encrypted Ephemeral Cookies (`core/vault/vault.py`, `core/vault/cookies.py`)**
   - Enforced `allowed_agent_ids` and `allowed_roles` fail-closed (rejecting corrupted JSON or non-list policy data) inside `OriginBoundSecretVault.inject_credential`.
   - Encrypted cookie payloads at rest via `OriginBoundSecretVault._encrypt` in `EphemeralCookieManager.store_session_cookies`, and removed the plaintext `json.loads` fallback in `retrieve_session_cookies` so tampered/cross-tenant ciphertexts fail closed with `ValueError`.

3. **Tenant-Isolated Terminal & Desktop (`core/universal_terminal/universal_terminal.py`, `core/universal_terminal/security_gateway.py`, `core/coworker/runtimes/terminal_runtime.py`)**
   - Isolated default per-tenant/company workspaces under `storage/tenant_workspaces/<tenant>/<company>/<session_id>`, selected `adapter_desktop_gui` for desktop profiles, and fixed `terminate()` adapter `terminate_process(session_id, pid)` / teardown/interrupt dispatch.
   - Removed global `/tmp` escape allowances in `TerminalSecurityGateway.verify_workspace_boundary` and `TerminalWorkerRuntime._resolve_safe_path`, enforcing `os.path.realpath` + `os.path.commonpath` confinement on session workspaces, `search_files`, `snapshot`, and `/api/terminal/execute` (`api_server.py`).

4. **Host Permission, Replay Protection & Control APIs (`core/host/agent.py`, `core/host/session.py`, `api_server.py`, `migrations/{common,pg}/0040_step11_p3_coworker_hands.{sql,down.sql}`)**
   - Enforced explicit human approval for install/uninstall actions, normalized app path/extension checks against `DENIED_BY_DEFAULT_APPS`, enforced `os.path.realpath` folder checks and URL/domain checks in `ZonataHostAgent.execute_command`, and scoped DB writes under `tenant_scope`.
   - Updated `HostSessionManager.verify_and_record_envelope` to verify `PAIRED` device public keys, timestamp drift (`<= 30s`), and Ed25519 signatures BEFORE recording nonces in `host_seen_nonces` under `tenant_scope` (no silent exception swallowing).
   - Added RBAC-gated, `db_tenant_scope`-bound `/api/host/status`, `/api/host/grants` (requiring `PAIRED` device ownership), `/api/host/execute` (checking kill switches and deriving human confirmation solely from verified human-approved `approvals` rows joined with `users`), `/api/host/kill`, and `/api/assistant/undo`.

5. **Single Floating Co-worker UI & Boundary Hardening (`core/ura_assistant_service.py`, `web/ura_assistant.js`, `web/ura_screens.js`)**
   - Enforced `company_permission` (`kind: cowork`) across all `COMPANY`-scoped tools in `TOOL_SPECS`, dispatched handlers on the tenant-scoped `svc`, and enforced caller RBAC in `_tool_decide_approval` and `_tool_change_setting`.
   - Added sourced memory (`source_ref`, `source_url`, `confidence`), `assistant_undo_snapshots`, and tenant-isolated `undo_action`.
   - Replaced the competing in-page `#view-ceo` chat in `web/ura_screens.js` with a unified floating `URAAssistant` bridge (keeping `/ask-ceo` smoke contract green while routing `/ceo`, `/ai-ceo`, `/assistant` directly to `window.URAAssistant.open()`), and removed inline `onclick=` DOM XSS vectors + added `safeUrl()` checks in `web/ura_assistant.js`.

---

## 2. Verification & Commands Run

- **Failing-first baseline:** `pytest tests/test_step11_p3_hands_coworker.py -v` -> `4 failed in 1.73s`.
- **Phase 3 acceptance & security suite (post-final edit):** `pytest tests/test_step11_p3_hands_coworker.py -v` -> **`5 passed in 11.29s`** (`test_01`–`test_05`).
- **Browser, Host, Co-worker, Assistant, Governed Terminal & Anti-Evasion Suites (post-final edit):** `pytest tests/test_step11_p3_hands_coworker.py tests/test_step3_*.py tests/test_governed_terminal_runtime.py tests/test_assistant_coworker_compound_mission.py tests/test_ura_assistant_service.py tests/test_ura_assistant_meetings.py -q` -> **`128 passed in 53.11s`**.
- **Universal Linux Terminal Fabric & Master Qualification (post-final edit):** `pytest tests/test_universal_linux_terminal_fabric.py tests/test_universal_terminal_master_qualification.py -q` -> **`46 passed in 10.56s`**.
- **Compliance linters (post-final edit):** `python3 scripts/anti_bypass_linter.py && python3 scripts/anti_evasion_linter.py` -> `[PASS]` (0 Rule 34 violations, 0 Rule 25 violations).
- **Pre-final-edit full UI shell & assistant jobs runs:**
  - `tests/test_ui_shell_smoke.py` reported `RESULT: all checks passed` in `ui_shell_smoke.js` functionally, failing exit code `1` only on offline external CSS fetch (`jsdomError: Could not load link: "https://fonts.googleapis.com/..."`).
  - `tests/test_ura_assistant_jobs.py` had a flaky background-thread race in `test_query_job_needs_company_scope` (`22 passed, 1 failed` standalone after earlier `test_limit_is_three_active_jobs` flake resolved).
- **Rule 85 Fix Lane & Baseline Resealing:** `python3 scripts/reseal_baselines_for_fix_lane.py && python3 scripts/generate_gap_register.py && python3 scripts/check_fix_lane.py --write-tracker` -> updated `STEP1-5_BASELINE.json`–`STEP1-9_BASELINE.json`, regenerated `GAP_REGISTER.md`, validated `15/15` fix requests structurally (`fix-014` & `fix-015` audited `Verdict: PASS` by `bde2c7ac-24d6-4a27-8825-0c978d1612c6`).

---

## 3. Rollback Procedure & Owner Actions

- **Rollback:** `git revert` the Phase 3 commit on `step11-operational-autonomy` and execute `migrations/{common,pg}/0040_step11_p3_coworker_hands.down.sql` to drop `assistant_undo_snapshots`, `host_seen_nonces`, RLS policies, and added `assistant_memory` columns.
- **Owner Actions Required:** Review and sign `fix-014` and `fix-015` alongside external OpenCode Supervisor review (`docs/reviews/step11-p3-review.md`) before proceeding to Phase 4 when advancing past local autonomous build gate.
