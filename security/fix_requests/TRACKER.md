# Step 10 Rule 85 Protected-Code Fix Tracker

**Generated From `security/fix_requests/fix-*.md` (Do Not Edit Hand-Written Statuses)**  
**Total Fix Requests:** `9` | **Structurally Complete:** `9` | **Strictly Signed (OpenCode + Owner):** `0`

| Fix ID | Title | Protected Files | Failing-First + Regression | OpenCode Review | Owner Signature |
|:---|:---|:---|:---|:---|:---|
| `fix-001` | ActionGateway tenant scope, Decimal spend precision, two-phase budget reserve/settle/release, and monthly spend limits | `core/action_gateway.py`, `core/authority/__init__.py`, `core/authority/budget_guard.py`, `core/authority/profiles.py`, `tests/test_action_gateway_authority.py`, `tests/test_organization_model.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-002` | Reject spoofable agent spec self-certification, enforce company-scoped certifications, and pre-reserve task tool budgets | `core/agents/__init__.py`, `core/agents/certification.py`, `core/agents/runtime.py`, `tests/test_agent_runtime.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-003` | Remove hardcoded peer/human/SOP approval stubs and require persisted PASSED verification reports before task completion | `core/verification/engine.py`, `core/verification/layers.py`, `core/work/service.py`, `core/sop/executor.py`, `core/authority/approvals.py`, `core/organization/service.py`, `scripts/step2_scenario.py`, `tests/test_verification_pyramid.py`, `tests/test_work_kernel.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-004` | OriginBoundSecretVault: supersede prior active ciphertexts on re-store and prefer active latest secret during injection | `core/vault/vault.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-005` | Add repo-root sys.path bootstrap to Step 7 scenario and red-team scripts | `scripts/step7_scenario.py`, `scripts/step7_redteam.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-006` | Hydrate integration feature flags and spend caps inside API and worker processes | `api_server.py`, `core/action_envelope.py`, `tests/test_step10b_integration_bootstrap_wiring.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-007` | Create the enterprise kill-switch matrix in the base schema before ActionGateway Step 1 | `core/db.py`, `tests/test_step10b_killswitch_bootstrap.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-008` | Mechanical Pydantic 1+2 dual-compatibility migration across core schema, LLM typed output, and tool contracts | `core/departments/schema.py`, `core/llm/typed_output.py`, `core/ports/llm.py`, `core/tools/contract.py`, `core/tools/registry.py`, `core/agents/runtime.py` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
| `fix-009` | Record Step 11 Phase 0 pinned & hash-locked worker packages and SPDX licenses in THIRD_PARTY_LICENSES.md | `THIRD_PARTY_LICENSES.md` | `COMPLETE` | `PENDING_EXTERNAL_OPENCODE_REVIEW` | `PENDING_OWNER_SIGNATURE` |
