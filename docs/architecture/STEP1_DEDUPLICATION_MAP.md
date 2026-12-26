# Step 1 — Engine Deduplication Map (Importers, Canonical Choice & Shims)

- **Scanned Commit:** `step0/pr3-baseline-audit-docs` (`afa12fc`, base `main` `ce2516e`)
- **Scan Scope:** `api_server.py`, `core/**/*.py`, `agent_factory/**/*.py`, `zonata/**/*.py`, and `tests/**/*.py`
- **Rule:** One canonical engine per responsibility; migrate active callers; keep compatibility shims (no deletions of history or breaking old tests).

## 1. Agent Factories

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `agent_factory.api.routes` | `1` (`api_server.py`) | `9` | **CANONICAL** (package `agent_factory/` + `core/agent_spec/`) |
| `core.agent_factory_runtime` | `0` | `3` | Retire with shim → `agent_factory` |
| `core.agent_factory_v2` | `1` (`core/v8_api_handler.py`) | `2` | Migrate caller in Step 1 PR 3; keep shim |
| `core.coworker.agent_factory_v2` | `0` | `2` | Retire with shim |
| `core.coworker.template_factory` | `0` | `0` | Retire with shim |
| `core.employee_factory_v7` | `2` (`core/ceo_workforce_controller.py`, `core/executive_workforce.py`) | `3` | Distinguish AI Employee lifecycle (Step 9) vs Agent Factory (Step 8); mark boundary |
| `core.enterprise_agent_factory` | `2` (`api_server.py`, `core/ai_ceo_operational_orchestrator.py`) | `1` | Legacy singleton DDL owner; migrate behind `agent_factory` port |
| `core.factory_integration` | `0` | `2` | Retire with shim |
| `core.tool_factory_v2` | `1` (`api_server.py`) | `1` | Scope explicitly to tool specs under `core/tools/`; add shim note |
| `zonata.agent_factory` | `2` (`api_server.py`, `zonata/__init__.py`) | `1` | Thin adapter delegating to `agent_factory/` |

## 2. Model Gateways

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.ports.llm` | `14` (`api_server.py`, `core/llm_runtime.py`, …) | `5` | **CANONICAL CONTRACT** (`LLMGatewayPort`) |
| `core.llm_runtime` | `12` (`api_server.py`, `core/assistant_service.py`, …) | `8` | **CANONICAL RUNTIME** (`LLMRuntime`) |
| `core.model_gateway` | `0` | `2` | **DEPRECATED SHIM** (zero prod importers) |
| `core.model_gateway_v4` | `0` | `3` | **DEPRECATED SHIM** (zero prod importers) |
| `core.model_router_v6` | `0` | `2` | **DEPRECATED SHIM** (zero prod importers) |
| `core.cognitive_model_router` | `0` | `2` | **DEPRECATED SHIM** (zero prod importers) |

## 3. Secret Vaults

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.vault.vault` | `5` (`api_server.py`, `core/db.py`, `core/a2a_interoperability_runtime.py`, `core/mcp_interoperability_runtime.py`, …) | `6` | **CANONICAL** (`OriginBoundSecretVault` behind `core/ports/secrets.py`) |
| `core.secret_vault` | `0` | `3` | Retire with shim → `core.vault.vault` |
| `core.vault_client` | `1` (`api_server.py`) | `3` | External HashiCorp Vault adapter behind `core/ports/secrets.py` |
| `core.benchmarks.vault` | `1` (`core/benchmarks/__init__.py`) | `2` | Rename/scope strictly as benchmark blind-scoring store (not a secret vault) |

## 4. Workflow Engines

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.ports.workflow` | `1` (`core/ports/__init__.py`) | `1` | **CANONICAL CONTRACT** (`WorkflowEnginePort`) |
| `core.temporal.adapter` | `3` (`core/temporal/__init__.py`, `core/ports/agent_runtime.py`, `core/chaos/simulator.py`) | `3` | Currently `SANDBOX` local loop; ADR (Temporal vs DBOS) in Step 4 |
| `core.automation_fabric.kestra_adapter` | `2` (`core/automation_fabric/__init__.py`, `core/automation_fabric/fabric.py`) | `0` | Wrap as optional adapter behind `WorkflowEnginePort` |

## 5. Approvals

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.authority.approvals` | `2` (`core/action_gateway.py`, `core/authority/__init__.py`) | `2` | **CANONICAL** authority approval gate |
| `core.cryptographic_approvals` | `1` (`api_server.py`) | `5` | **CANONICAL** cryptographic signature verifier used by `core.authority.approvals` |
| `core.approvals` | `14` (`api_server.py`, `core/a2a_interoperability_runtime.py`, …) | `9` | Legacy facade; keep compatibility shim delegating to `core.authority.approvals` |
| `core.approval_binder` | `0` | `1` | Retire with shim |
| `core.approval_revocation` | `0` | `2` | Retire with shim (merge revocation into canonical engine in Step 2) |

## 6. Policy Engines

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.policy_engine_v2` | `6` (`core/adversarial_suite.py`, `core/ai_ceo_operational_orchestrator.py`, …) | `3` | **CANONICAL** (`PolicyEngineV2` behind `core/ports/authorization.py`) |
| `core.coworker.node_policy` | `3` (`core/coworker/computer_node.py`, `github_pr.py`, `improvement_loop.py`) | `1` | Sub-policy adapter feeding `PolicyEngineV2` (Step 2/6) |

## 7. Browser Runtimes

| Module | Prod Importers | Test Importers | Decision |
|---|---|---|---|
| `core.ports.browser` | `3` (`core/capability_probe.py`, `core/browser/engine.py`, `core/ports/__init__.py`) | `3` | **CANONICAL CONTRACT** (`BrowserPort`) |
| `core.browser` | `2` (`core/browser/challenge_policy.py`, `core/ports/browser.py`) | `3` | **CANONICAL ENGINE** |
| `core.browser_use_execution_runtime` | `4` (`api_server.py`, `core/tenancy.py`, `zonata/browser_use_adapter.py`, `zonata/temporal_adapter.py`) | `5` | Wrap behind `BrowserPort` (evaluate Playwright + Browser Use/Stagehand in Step 6) |
| `core.browser_robot` | `0` | `2` | Retire with shim |
