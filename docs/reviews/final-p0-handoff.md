# Final Phase 0 — Handoff (Builder)

**Branch:** `final-operational` (from `main` `15e9ddf`)  
**Fix requests:** `fix-030` … `fix-035` (unsigned)

## Delivered
- A1: lazy tool-registry import in `core/ports/agent_runtime.py`.
- A2: `AgentSkillRegistry.list_skills()`.
- A3: JSON 500 wrapper with request id and no internal detail for GET/POST/PUT/PATCH/DELETE.
- A4: A2A agent card returns 503 `NOT_CONFIGURED` without a signing key.
- A5: validator unions explicit and registered tools; Step 4 scenario uses `document_search`.
- Cold-start CI (`ci-final.yml`) boots the real server and runs `scripts/cold_start_smoke.py`.
- `docs/reports/FINAL_BASELINE.md` with A1–A9, capability statuses and free-tier limits.

## Failing first → passing (real output)
Baseline `dea03f4` with only the new tests added:
```
6 failed, 0 passed
FAILED test_a1_api_server_imports_from_a_clean_process
FAILED test_a2_agent_skill_registry_lists_skills
FAILED test_a3_unhandled_error_payload_is_json_500_without_detail
FAILED test_a4_agent_card_without_signing_key_returns_503
FAILED test_agent_runtime.py::test_02_unconfigured_capability_tool_never_invoked
FAILED test_step4_qualification_scenario.py::...::test_milestone_02_runtime_ports_and_compiler
```
After:
```
14 passed
```
Real server:
```
{"status": "PASS", "checks": {"readyz": true, "register": true, "login": true,
 "token": true, "skills": true, "mcp_servers": true, "companies": true,
 "logout": true, "old_token_refused": true}}
```

## What is still not live
Owner cockpit `/api/owner/*` and screen (Phase 7); Records tree (Phase 3); co-worker
node/browser/desktop (Phase 5); scheduler, storage, email, connectors (Phases 2/6);
live model (no key); self-improvement (Phase 8). All are reported honestly as
`NOT_IMPLEMENTED` / `PARTIAL` / `NOT_CONFIGURED` / `UNVERIFIED_ON_REAL_HOST`.

## Rollback
`git revert` the Phase 0 commit; no destructive migration. Each fix request lists
its own rollback.

## Owner actions
1. Approve the `main` deploy branch (no deploy performed).
2. Push the branch; GitHub Actions is authoritative.
3. Sign or reject `fix-030` … `fix-036`.
