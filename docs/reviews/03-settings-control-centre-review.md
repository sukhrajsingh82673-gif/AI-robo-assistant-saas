# OpenCode Review: Prompt 03 — Settings Control Centre

**Branch:** `settings-control-centre`  
**Base:** `main` @ `8453f707258bcd88540e3dc0d26781bd26546ea4`  
**Review date:** 2026-12-14  
**Verdict:** **FAIL**

Review stopped after blockers were confirmed. No code was edited, pushed, merged, signed, or attested during this review. No secret values are reproduced below.

## Blocking findings

1. `resolve_runtime_value` is fail-open when settings lookup raises.
2. `wf_max_concurrent_agents` is not clamped by the company cap.
3. Cross-process legacy settings cache is not invalidated.
4. `tests/test_ui_shell_smoke.py::test_ura_ui_shell_smoke` is red.
5. Migration `0046` tables have `tenant_id` but no forced PostgreSQL RLS.
6. The branch contains uncommitted work only; no `origin/settings-control-centre` exists.

## Acceptance matrix

### 1. Branch/work commit and protected hashes — FAIL

`HEAD` equals `main`; all Prompt 03 work is uncommitted:

```text
$ git rev-parse HEAD
8453f707258bcd88540e3dc0d26781bd26546ea4

$ git rev-parse main
8453f707258bcd88540e3dc0d26781bd26546ea4

$ git diff --stat main..HEAD
(no output)

$ git ls-remote --heads origin settings-control-centre
(no output)

$ git show-ref --verify --quiet refs/remotes/origin/settings-control-centre
NO_BRANCH
```

Protected-file hash verification of `security/fix_requests/fix-070.md`:

```text
protected_entries 34
pre_hash_mismatches 5
post_hash_mismatches 0
```

The 29 existing protected files match `git show main:<path> | sha256sum`. The 5 mismatches are the 5 `NEW` files whose pre-hash is intentionally all zeros because they do not exist on `main`. Post-hashes all match.

Baseline review:

```text
semantic_diffs 0
file_key_sets_same True
changed_entries STEP1-5 26
changed_entries STEP1-6 28
changed_entries STEP1-7 29
changed_entries STEP1-8 30
changed_entries STEP1-9 31
```

Only `sha256` strings changed in the baselines. No signature/owner/reviewer field changed.

### 2. Clean `main` preservation tests — FAIL

Clean worktree at `8453f707258bcd88540e3dc0d26781bd26546ea4`:

```text
$ pytest -q tests/test_preservation_step10.py -k 'test_02 or test_05'
2 failed, 3 deselected in 44.88s
```

Exact failure:

```text
PreservationViolationError: Protected Step 1-9 path changed without signed fix-<id> (A): security/OWNER_BETA_ATTESTATION.md
```

`main` already fails independently of this branch because `security/OWNER_BETA_ATTESTATION.md` is tool-authored and unsigned. The owner replacement is not present on `origin/main`.

### 3. Ten settings changed over real HTTP — PASS

Real HTTP runs in the Prompt 03 harness changed at least these ten settings:

```text
term_allowed_command_prefixes
coworker_working_hours
files_antivirus_enabled
wf_max_concurrent_agents
ai_tenant_data_class
llm_provider
usage_token_cap_action
agent_disabled_types
agent_behavior_preset
coworker_enabled
```

Enforcer-forced example:

```text
$ term_allowed_command_prefixes='ls'  -> HTTP 200
$ POST /api/terminal/execute {"command":"echo review"}
HTTP 403 {"blocked": true, "code": "SETTING_DISABLED",
          "error": "Command 'echo' is not in 'term_allowed_command_prefixes'."}
```

Approval-gate example:

```text
POST /api/settings/v2/presets/apply {"preset":"low"} as agent
{"code": "APPROVAL_REQUIRED",
 "error": "'agent_behavior_preset' requires human approval before it can be applied."}
```

Additional enforced values:

```text
coworker_working_hours='00:00-00:01' -> HTTP 200
POST /api/coworker/mission -> HTTP 403
"Co-worker dispatch blocked outside configured working hours (00:00-00:01 UTC)."

files_antivirus_enabled=false without reason -> HTTP 400 VALIDATION_ERROR
"Turning off upload antivirus scanning requires a written audit reason (at least 3 characters)."

files_antivirus_enabled=false with reason -> HTTP 200 applied
GET /api/settings/v2/audit?key=files_antivirus_enabled -> HTTP 200, audit event present
```

The Prompt 03 test file passes 11/11:

```text
$ pytest -q tests/test_prompt03_settings_control_centre.py
11 passed in 63.90s
```

### 4. Cross-tenant/RBAC matrix — FAIL

Most access controls held:

```text
member protected setting        -> PERMISSION_DENIED (agents.manage)
member secret write             -> PERMISSION_DENIED (secrets.manage)
member bulk/import/preset       -> PERMISSION_DENIED
agent protected setting         -> PERMISSION_DENIED (security.manage)
agent secret write              -> PERMISSION_DENIED (secrets.manage)
agent bulk/import               -> APPROVAL_REQUIRED
agent preset                    -> APPROVAL_REQUIRED
other tenant explicit company   -> PERMISSION_DENIED
"The requested company is outside the authenticated membership."
other tenant bulk/preset        -> PERMISSION_DENIED
owner import protected keys     -> HTTP 200 applied_count=1
skipped: [{"key":"llm_api_key","reason":"excluded"}]
```

Failure: migration state can be written by a read-only member. `rbac.require_write` errors are caught per key, but the service still inserts `settings_user_migration_state` and returns success:

```text
member migration first  -> {"already_migrated": false, "migrated": true, "success": true}
member migration second -> {"already_migrated": true, "migrated": true, "success": true}
```

A 2 MB migration payload was also accepted without a size limit:

```text
huge migration 2MB -> HTTP 200 {"migrated": true, "success": true}
```

This does not write a protected setting value, but it lets an unauthorized member mark migration complete and skip a later legitimate migration. Treat as a control bypass for migration state.

### 5. Scope loosening, terminal deny-list, data-class firewall — FAIL

Company cap was set to 2; department override was set to 50; dispatch measured 12 concurrent:

```text
company parallel cap=2 HTTP 200
dept parallel override=50 HTTP 200
dispatch dept_loose HTTP 200
{"configured_limit": 50, "measured_max_concurrent": 12,
 "results": [{"name":"t0","status":"COMPLETED"}, ...]}
```

Expected maximum was 2. `core/workforce_scheduler.py::behavior_profile` applies the department/agent override directly and does not clamp it with the company cap.

Terminal hard deny-list remains enforced by `TerminalSecurityGateway.check_forbidden` in `core/universal_terminal/execution_gateway.py`; a setting did not widen it in the reviewed path. The data-class firewall test `C4` passed. The parallelism failure is sufficient to fail this item.

### 6. Fail-closed lookup, strict precedence, cache invalidation — FAIL

Forcing resolver failure produced an allow decision:

```text
resolve_runtime_value('term_execution_enabled', default=True) -> True
TerminalSecurityGateway.check_settings_policy('echo hi') -> (True, None)
```

`core/settings/service.py::resolve_runtime_value` catches `Exception` and returns the supplied default:

```python
except Exception:
    return definition.default if default is None else default
```

When the caller supplies `default=True`, an unavailable settings store makes the terminal policy allow. This violates the truth rule that an unavailable control must never fall back to allow.

Cache invalidation across processes also fails; see item 10.

### 7. Secret canary — PASS

Prompt 03 test `C8` passed. A canary secret was written, then searched through API responses, SQLite DB bytes, and server log bytes:

```text
write -> 200
GET /api/settings/v2/secrets          canary_hit False
GET /api/settings/v2/values           canary_hit False
GET /api/settings/v2/effective        canary_hit False
GET /api/settings/v2/audit            canary_hit False
GET /api/settings/v2/export           canary_hit False
db_file_canary_hit                    False
server_log_canary_hit                 False
```

No secret value was printed in this review.

### 8. Postgres 16 migration and RLS — FAIL

Migration `0046` creates both tables with `tenant_id`, but contains no `ENABLE ROW LEVEL SECURITY`, no `FORCE ROW LEVEL SECURITY`, and no policy:

```text
llm_usage_ledger             tenant_id present; no RLS
settings_user_migration_state tenant_id present; no RLS
```

`core/settings/schema.py` applies only the `CREATE TABLE`/index statements from `0046`; it adds no RLS. Existing RLS in `migrations/pg/0013_agent_factory_core.sql` is limited to the `af_*` tables and does not cover these new tables.

A live PostgreSQL 16 run was not completed, so runtime behavior remains unverified; the missing forced RLS is already a failure for the stated requirement.

### 9. Staging-only antivirus scan mode — MISSING

`SandboxAntivirusProvider` exists in `core/ports/antivirus.py`, but `resolve_antivirus_provider()` returns `NotConfiguredAntivirusProvider` for `APP_ENV` in `staging`, `production`, and `prod`:

```python
if app_env in ("staging", "production", "prod"):
    return NotConfiguredAntivirusProvider()
```

The sandbox is therefore not selectable in staging. `web/ura_settings.js` also has no `PARTIAL` badge/state for antivirus. The requested staging-only `PARTIAL` mode is missing, not merely production-refused.

### 10. Multi-process cache invalidation — FAIL

A second process cached `app_high_contrast=False`, the API then applied `True`, and the second process still returned the stale cached value while the database held `true`:

```text
child before        False
api_set_true        HTTP 200
child after_cached  False
child after_raw     [('company', 'comp_tnt_...', 'true')]
```

The stale value persisted for the full 6-second test window and has no bounded TTL. `core/settings_service._effective_cache` is per-process and only the writer process clears it. `core/settings/resolver.py` uses a revision key and is safer, but legacy callers of `settings_service.get_effective_setting` stay stale across workers until restart or local cache clear.

### 11. UI, 16 sections, 323 settings, ACTION/HIDDEN — FAIL

Prompt 03 `C10` passed the registry counts and the handoff claims 16 sections / 323 settings / 2 ACTION / 4 HIDDEN. However the real UI smoke test is red:

```text
$ pytest -q tests/test_ui_shell_smoke.py::test_ura_ui_shell_smoke
1 failed in 36.14s
FAIL terminal locked card
RESULT: 1 failed
```

`tests/ui_shell_smoke.js` expects `#view-terminal` to contain `This screen is hidden` after `URASettings.set('terminalOn', false)`; that assertion fails. The 2 ACTION / 4 HIDDEN presentation was not manually verified in Chromium, and `/settings-legacy` was not checked.

### 12. Coverage matrix — UNVERIFIED

A full matrix mapping every setting to domain/CAT/section, catalog membership, enforcer, enforcement proof, and tenant scope was not produced. The handoff claims 16 sections / 323 settings and `C10` passed registry counts, but complete coverage was not independently verified. Mark UNVERIFIED.

### 13. Regression — FAIL

```text
$ pytest -q ... > /data/data/com.termux/files/usr/tmp/opencode/regression_p3.out
3 failed, 182 passed in 328.62s
```

Failures:

```text
tests/test_preservation_step10.py::TestStep10PreservationContract::test_02_preservation_cryptographic_hashes
tests/test_preservation_step10.py::TestStep10PreservationContract::test_05_cumulative_steps1_to_9_preservation_check
tests/test_ui_shell_smoke.py::test_ura_ui_shell_smoke
```

The preservation failures reproduce on clean `main` and are caused by `security/OWNER_BETA_ATTESTATION.md`. The UI smoke failure is a red test on a touched UI surface and blocks acceptance.

## Final verdict

**FAIL.** Do not merge, push, tag, sign, or attest this branch. Resolve at minimum:

1. Make settings lookup fail closed.
2. Clamp department/agent parallelism to the company cap.
3. Add cross-process invalidation for the legacy settings cache.
4. Fix `tests/ui_shell_smoke.js` (`terminal locked card`).
5. Add forced RLS for `llm_usage_ledger` and `settings_user_migration_state`.
6. Commit the work on a real branch and resolve the unsigned `security/OWNER_BETA_ATTESTATION.md` preservation failure.

## Evidence files

- `/data/data/com.termux/files/usr/tmp/opencode/regression_p3.out`
- `/data/data/com.termux/files/usr/tmp/opencode/p3_custom.out`
- `/data/data/com.termux/files/usr/tmp/opencode/p3_perms.out`
- `/data/data/com.termux/files/usr/tmp/opencode/p3_secret.out`
- `/data/data/com.termux/files/usr/tmp/opencode/p3_cache5.out`
- `/data/data/com.termux/files/usr/tmp/opencode/pres_main.out`
