# Step 11 Phase 2 Handoff — Brain, Agent Runtime & Agent Factory

**Branch:** `step11-operational-autonomy`  
**Role:** BUILDER (Antigravity)  
**Fix Lane Requests:** [fix-012.md](file:///data/data/com.termux/files/home/AI-robo-assistant-saas/security/fix_requests/fix-012.md), [fix-013.md](file:///data/data/com.termux/files/home/AI-robo-assistant-saas/security/fix_requests/fix-013.md)  
**Architecture Authority Record:** [STEP11_P2_MODEL_AUTHORITY.md](file:///data/data/com.termux/files/home/AI-robo-assistant-saas/docs/reports/STEP11_P2_MODEL_AUTHORITY.md)

---

## 1. What Changed

1. **Unified Model Gateway Authority (`core/ports/llm.py`, legacy routers consolidated):**
   - Established `core/ports/llm.py` (`LLMGatewayPort` / `llm_gateway`) as the single gateway authority; updated `core/model_gateway.py`, `core/model_gateway_v4.py`, `core/model_router_v6.py`, and `core/cognitive_model_router.py` with `uses_unified_gateway = True`, current model IDs (`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `gpt-5`, `gemini-2.5-flash`), and unified `tenant_model_policy.validate_dispatch` validation.
   - Registered all 9 model provider adapters (`anthropic`, `openai`, `google`, `xai`, `openrouter`, `openai_compatible`, `ollama`, `vllm`, `llamacpp`) plus `sandbox`, added live `/models` discovery (`discover_models` + `llm_model_registry` table) and `generate_with_provider(...)`.
   - Enforced `validate_credential_material` (rejecting consumer web tokens `sk-ant-sid`, `sessionkey=`, `__secure-next-auth.session-token`) and `validate_endpoint_policy` (rejecting `claude.ai`, `chatgpt.com`, `chat.openai.com`, `grok.com`, `gemini.google.com`).
   - Added `evaluate_replacement()` gating cheaper candidate models against per-task accuracy/hallucination/compliance thresholds (`TASK_EVAL_THRESHOLDS`).
   - Fixed `core/llm/budget.py` active-period budget updates so lowering a spend cap mid-period updates the active row rather than creating an ignored duplicate, and replaced SQLite-only `MAX(0, ...)` with ANSI `CASE WHEN` for PostgreSQL 16 compatibility.
   - Fixed `core/llm/policy.py` so `CONFIDENTIAL`, `RESTRICTED`, and `HIGHLY_RESTRICTED` documents are blocked from non-sovereign external providers even when permitted by `allowed_providers`, and prevented fallback suppression of `DataPolicyViolationError`, `ValueError`, and `BudgetExhaustionError`.

2. **F8 Remediation — Zero Silent Pollinations Default Egress (`core/llm_runtime.py`, `core/ports/llm.py`):**
   - Blocked `embedded_free` (`Pollinations`) default egress across `resolve_config`, `_ordered_attempts`, `status()`, `chat()`, and `LLMGatewayPort.probe()` whenever `APP_ENV` or `ZONATA_ENV` is `staging`/`production`/`prod`, or `ZONATA_STRICT_AUTH=1` / `ZONATA_PRODUCTION=1`.
   - When no real local/API key provider is configured in staging/production, both `LLMRuntime` and `LLMGatewayPort.probe()` return `NOT_CONFIGURED` honestly.

3. **Durable Crash Recovery (`core/langgraph/adapter.py`, `core/temporal/activities.py`, `core/adk/coordinator.py`, `core/adk/session.py`, `core/ports/agent_runtime.py`):**
   - `LangGraphRuntimeAdapter.execute_agent` commits KMS-encrypted checkpoints immediately after tool execution and records run-level + per-step idempotency keys so resumed runs never re-execute committed tools.
   - Added `TemporalActivities.adk_team_activity` wired to `HierarchicalTeamCoordinator` and DB-persisted KMS-encrypted `ZonataADKSessionService` (`adk_sessions` table, scoped via `tenant_scope` with cross-tenant conflict prevention).
   - Fixed duplicate `get_runtime_status` in `core/ports/agent_runtime.py` and invalid `PostgresCheckpointer` context manager usage in `core/langgraph/adapter.py`.

4. **Agent Factory Live Adapters & Production Startup Gate (`agent_factory/`, `api_server.py`, `migrations/`):**
   - Replaced `FakeApprovalPort`, `FakeRuntimePort`, `FakeWorkforcePort` on `AgentFactoryRouter` with `ZonataApprovalAdapter` (aligned to `approvals` schema), `ZonataRuntimeAdapter` (`STOPPED` compliant, `local_agent_runtime` task execution), and `ZonataWorkforceAdapter`, plus fail-closed `ZonataDlpAdapter`.
   - Added `assert_no_fake_agent_factory_ports(router)` wired into `api_server.py::run_server` startup gate for `staging`/`production`/`prod`.
   - Added full certified lifecycle routes (`POST /api/v8/agent-factory/agents/request`, `/releases/{id}/decide` with optional `auto_deploy`, `POST /deployments`, `POST /agents/{id}/execute`) with RBAC, fail-closed DLP, `created_by` & self-approval enforcement (routes + SQLite & PG `0013` triggers), FK ordering fix (`SingleAgentPipeline`), ANSI `CASE WHEN` in `quotas.py`, and tenant-isolated `GET /evidence/{id}`.
   - Moved HTTP `GET/POST/DELETE /api/v8/agent-factory/*` behind `_get_auth_context()`, `_resolve_company_id()`, and `_enforce_tenant_fairness()` in `api_server.py` (keeping only public `/health` and `/ready`).
   - Added `migrations/{pg,common}/0039_step11_p2_model_registry_adk_sessions.{sql,down.sql}` with PostgreSQL 16 RLS on `adk_sessions`, and fixed `migrations/migration_manager.py` to exclude `*.down.sql` rollbacks and deduplicate dialect overrides.

---

## 2. Commands Run & Observed Output

1. **Failing-First Proof (`tests/test_step11_p2_brain_factory.py` before Phase 2 fixes):**
   - `pytest tests/test_step11_p2_brain_factory.py -v` -> `5 failed` (`test_01`..`test_05`).
2. **Post-Remediation Phase 2 & Core Brain/Runtime/AF Suite:**
   - `pytest tests/test_step11_p2_brain_factory.py tests/test_llm_gateway.py tests/test_agent_runtime.py tests/test_step4_langgraph_runtime.py tests/test_step4_temporal_runtime.py tests/test_step4_google_adk_runtime.py tests/test_step4_framework_split_chaos.py tests/test_step4_governed_mcp.py tests/agent_factory/ tests/test_gemma4_*.py tests/test_v4_*.py tests/test_v6_*.py tests/test_company_os.py tests/test_overview_production.py -q`
   - Observed: **`238 passed in 33.56s`** (0 failed, 0 skipped).
3. **Rule 25 & Rule 34 Linters:**
   - `python3 scripts/anti_bypass_linter.py && python3 scripts/anti_evasion_linter.py`
   - Observed: `[PASS] Zero Rule 34 port bypass violations` and `[PASS] Zero Rule 25 anti-evasion or captcha solver violations`.
4. **Independent Auditor Chain:**
   - Initial audit (`43ce86bc`) -> identified 3 Blockers, 7 Majors, 6 Minors (`FAIL`).
   - Re-audit (`6318d50d`) -> confirmed 3 initial Blockers & 7 Majors remediated; flagged 1 Blocker (`migration_manager.py` scanning `.down.sql`), 3 Majors (`adk_sessions` RLS/conflict guard, fail-closed `GET /evidence/{id}`, PG `af_release_guard`), 3 Minors (`FAIL`).
   - Final Fix Verification (`cddcd681-5571-4d76-8b39-5e3f32364541`) -> verified all 7 remaining fixes cleanly: **`Verdict: PASS`**.

---

## 3. Rollback & Owner Actions

- **Rollback Migration:** Run `migrations/{pg,common}/0039_step11_p2_model_registry_adk_sessions.down.sql` or `git revert <commit>`.
- **Owner Actions:** Sign `fix-012` and `fix-013` once external OpenCode Supervisor completes Phase 2 review (`docs/reviews/step11-p2-review.md`). Live hosted LLM provider tests (OpenAI / Anthropic / Gemini / Ollama daemon) remain gated on owner API keys or local Ollama daemon (`NOT_CONFIGURED` when unset in staging/production).
