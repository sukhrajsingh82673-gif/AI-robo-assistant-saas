# Prompt 06 — The Co-worker Computer: Builder Handoff

- **Branch:** `coworker-computer` (created from `main` at `3d7bb25`)
- **Fix request:** `security/fix_requests/fix-079.md` (unsigned; awaits independent OpenCode review and human Owner signature)
- **Migration:** `0049_step12_p6_coworker_computer.sql` (+ `.down.sql` rollback) for both `migrations/common/` and `migrations/pg/` (ENABLE + FORCE RLS using `current_setting('zonata.tenant_id', true)`).

## What Existed Today (Verified Before Writing)
- `core/coworker/fleet/node_registry.py` and `node_security_protocol.py` were pure in-memory dicts; `node_security_protocol.py` fell back to hardcoded `"default_zonata_secret"` (removed; now fails closed).
- `web/apple_governed_terminal.js` had 0 `fetch` calls and rendered hardcoded fake `Container #419` / `LIVE TELEMETRY` / `18ms` execution logs; `web/assistant_coworker_workspace.js:835` unconditionally mounted it.
- `api_server.py:_internal_tick()` called non-existent `self._read_body_bytes()`, silently dropping POST body parameters.
- `core/settings/secrets.py` (`SettingsSecretVault`) provides real AES-256-GCM encryption and write-only metadata; it holds **both** the OpenRouter API key (`ai_openrouter_api_key`) and the Co-worker GitHub token (`coworker_github_token`, referenced by `coworker_github_token_ref`). Neither uses legacy `core/vault/vault.py` or `core/secret_vault.py`, both of which now fail closed (`NOT_CONFIGURED`) without an explicit master key.
- `core/path_safety.py` and `core/telemetry/sanitizer.py` reused for workspace containment and automatic secret redaction.
- `playwright` was not installed on this Termux host; `THIRD_PARTY_LICENSES.md` drifted (`1.65.2` vs `1.66.0` in `requirements/browser.txt`) and omitted `websockets==15.0.1`.

## What Was Built
1. **Migration `0049`** (`coworker_nodes`, `coworker_pairing_codes`, `coworker_node_nonces`, `coworker_node_tasks`, `coworker_node_screenshots`, `self_improvement_proposals`) with PostgreSQL 16 forced RLS and `.down.sql` rollback.
2. **Control Plane & Policy:**
   - `core/coworker/node_policy.py`: fail-closed evaluator enforcing KillSwitchMatrix (`GLOBAL`/`TENANT`/`COMPANY`), `coworker_enabled`, `coworker_cap_*`, `term_allowed_command_prefixes` (includes `uname` for F8) + hard deny-list + shell-chain block, workspace-only path containment (deletes outside workspace strictly refused), `coworker_allowed_websites`, `coworker_allowed_apps` + Rule 11 SPDX licence gate, GitHub PR-only policy (never pushes to `main`/`master`, never merges, never changes branch protection), `human_takeover` triggers, and `TelemetrySanitizer` secret redaction.
   - `core/coworker/computer_node.py`: DB-backed node registry, CSPRNG single-use expiring pairing codes (SHA-256 hashed), AES-GCM encrypted per-node signing secrets, HMAC-SHA256 signature verification (`±300s` drift + persistent nonce replay rejection), instant kill-switch revocation, single-company isolation, honest `BLOCKED_NO_NODE` capabilities, screenshot ring-buffer retention, and in-memory `package.tar.gz` download.
   - `core/coworker/github_pr.py`: secret-store token lookup, PR-only branch/commit/PR helper (`NOT_CONFIGURED` when no token stored).
   - `core/coworker/improvement_loop.py`: evidence-bound daily improvement loop (`NOT_CONFIGURED` without a model, drops empty-evidence proposals, respects `self_improvement_enabled` + `self_improvement_repo`, flags protected files `requires_fix_lane`, files notes to Records → Reports).
   - `core/coworker/node_api.py` & `api_server.py`: user-authenticated and HMAC-signed node routes inside `db_tenant_scope`; fixed `_internal_tick()` POST body capture.
3. **Downloadable Node Package (`coworker_node/`):** `agent.py`, `requirements.txt` (pinned `playwright==1.66.0`, `websockets==15.0.1`), `install.sh`, `uninstall.sh`, `install.ps1`, `uninstall.ps1`, `README.md`. No admin/sudo required, outbound-only polling, `shell=False`.
4. **Honest UI (`web/coworker_node_panel.js`):** replaces unconditional fake terminal in `web/assistant_coworker_workspace.js` (keeping `apple_governed_terminal.js` gated to `window.USE_SAMPLE_DATA === true` so existing contract test stays green). Shows `"No computer connected — connect one in Settings"` when disconnected, never a fake prompt.
5. **Settings & Licences:** added `coworker_workspace_dir`, `coworker_github_allowed_repos`, `coworker_github_token_ref`, `self_improvement_enabled`, `self_improvement_repo`; wired & behaviour-tested in `core/settings/registry.py` and `core/settings/truth.py`; updated `THIRD_PARTY_LICENSES.md` (`playwright==1.66.0`, `websockets==15.0.1`, Rule 11 evaluation of `anomalyco/opencode` MIT and `Aider-AI/aider` Apache-2.0).

## Rule 11 Licence & Evaluation Table
| Package / Agent | Version | Licence | Status |
|---|---|---|---|
| `playwright` | `1.66.0` | `Apache-2.0` | Pinned in `requirements/browser.txt` & `coworker_node/requirements.txt` |
| `websockets` | `15.0.1` | `BSD-3-Clause` | Pinned in `requirements/agents.txt` & `coworker_node/requirements.txt` |
| `anomalyco/opencode` | Evaluated | `MIT` | Optional external CLI (NOT bundled) |
| `Aider-AI/aider` | `v0.86.2` | `Apache-2.0` | Optional external CLI (NOT bundled) |

## Acceptance Test Results (F1–F13)
| # | Test | Result | Evidence |
|---|---|---|---|
| F1 | No node connected | **PASS** | `test_01_f1_no_node_connected_reports_blocked_no_node` + `coworker_terminal_ui_test.js` (`BLOCKED_NO_NODE`, honest terminal text) |
| F2 | Pair with wrong or expired code | **PASS** | `test_02_f2_wrong_or_expired_pairing_code_refused` (invalid, reused, and expired codes refused 401) |
| F3 | Revoke a node | **PASS** | `test_03_f3_revoke_node_blocks_further_signed_messages` (subsequent heartbeat & poll rejected 403) |
| F4 | Unsigned or replayed message | **PASS** | `test_04_f4_unsigned_wrong_sig_stale_ts_and_replayed_nonce_rejected` (unsigned, tampered sig, stale ts, duplicate nonce all rejected) |
| F5 | Policy test: command outside allow-list; delete outside workspace | **PASS** | `test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover` (cmd, `/etc/passwd`, traversal, GitHub `main`/merge refused 403; CAPTCHA → `HUMAN_TAKEOVER`) |
| F6 | **(owner)** pair the real PC | `UNVERIFIED_ON_REAL_HOST` | Run commands in `coworker_node/README.md` step 1 |
| F7 | **(owner)** open website, read, screenshot | `UNVERIFIED_ON_REAL_HOST` | Server stores masked PNG in Records → Evidence with SHA-256 & retention (metadata-only returns `PARTIAL`); Playwright runtime unverified here — run commands in `coworker_node/README.md` step 2 |
| F8 | **(owner)** run `uname -a`, create workspace file | `PARTIAL` | Policy-level confinement only (NOT an OS sandbox; container/WSL sandbox required). Bare `python3`/`node` removed from default allow-list. Run commands in `coworker_node/README.md` step 3 |
| F9 | **(owner)** sign up on test site → `human_takeover` | `NOT_IMPLEMENTED` | Unbuilt on node agent (`account.signup`, `account.signin`, `browser.click`/`type`/`upload`/`download`, `desktop.open`/`install`/`uninstall`, node `github.commit`/`push` all return `501 NOT_IMPLEMENTED`; takeover triggers still return `202 HUMAN_TAKEOVER`) |
| F10 | **(owner)** create repo/branch/commit/PR; `main` refused | `UNVERIFIED_ON_REAL_HOST` | Run commands in `coworker_node/README.md` step 5 (token stored in `SettingsSecretVault`, same store as OpenRouter key `ai_openrouter_api_key`) |
| F11 | Secrets in logs | **PASS** | `test_06_f11_secrets_redacted_in_task_results_logs_and_api` (canary `ghp_...` absent from API & server logs) |
| F12 | Improvement loop | **PASS** | `test_07_f12_improvement_loop_honest_without_model_and_drops_empty_evidence` (`NOT_CONFIGURED` without model; empty evidence dropped) |
| F13 | Full regression and preservation check | **PASS (local)** | See local verification results below; PG16 forced RLS test `test_08_pg16_0049_tables_and_forced_rls` wired in `.github/workflows/ci.yml` |

## Rollback Steps
- PostgreSQL: `psql "$DATABASE_URL" -f migrations/pg/0049_step12_p6_coworker_computer.down.sql`
- SQLite: apply `migrations/common/0049_step12_p6_coworker_computer.down.sql`
- Owner PC: run `coworker_node/uninstall.sh` (or `uninstall.ps1`).
- Code: `git revert <commit>` or stay on `main` (`3d7bb25`).

## Owner Next Steps
1. Review & push `coworker-computer` to trigger GitHub Actions (including PG16 `test_08_pg16_0049_tables_and_forced_rls`).
2. Complete OpenCode review and sign `security/fix_requests/fix-079.md` when ready.
3. Download `coworker_node/` on your PC and execute F6–F10 from `coworker_node/README.md`.
