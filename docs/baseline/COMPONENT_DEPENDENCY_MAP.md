# ZONATA — Component Dependency Map (Step 0)

```mermaid
flowchart TD
  UI["web/ SPA (vanilla JS + ura_settings.js)"] --> API["api_server.py (12,751L monolith)"]
  API --> Auth["core/auth.py + core/identity/ + security/public_routes.json"]
  API --> Health["core/baseline/health.py (/healthz, /readyz)"]
  API --> Settings["core/settings/ (V2 control centre)"]
  API --> Org["core/org_builder/ + core/company_setup/"]
  API --> AF["agent_factory/api/routes.py"]
  API --> Gov["core/action_gateway.py + core/policy_engine_v2.py + core/killswitch_matrix.py"]
  Gov --> App["core/cryptographic_approvals.py + core/approvals.py"]
  Gov --> Led["core/evidence_ledger.py"]
  API --> LLM["core/llm_runtime.py -> core/ports/llm.py"]
  API --> RT["core/langgraph/ + core/adk/ + core/temporal/ (currently SANDBOX local loops)"]
  API --> DB["core/db.py (SQLite/PG16) + migrations/pg_runner.py (51 PG migrations)"]
  API --> Conn["core/connectors/wave1/ (replay fixtures; live returns {})"]
```

## Known Duplicate Subsystems (Consolidate in Step 1)

| Responsibility | Canonical Target | Duplicates / Legacy Shims |
|---|---|---|
| Model Gateway | `core/ports/llm.py` + `core/llm_runtime.py` | `core/model_gateway.py`, `core/model_gateway_v4.py`, `core/model_router_v6.py`, `core/cognitive_model_router.py` |
| Agent Factory | `agent_factory/` + `core/agent_spec/` | `core/agent_factory_runtime.py`, `core/agent_factory_v2.py`, `core/coworker/agent_factory_v2.py`, `core/coworker/template_factory.py`, `core/employee_factory_v7.py`, `core/enterprise_agent_factory.py`, `core/factory_integration.py`, `core/tool_factory_v2.py`, `zonata/agent_factory.py` |
| Secret Vault | Single port in `core/ports/secrets.py` (adapter choice in Step 1/3) | `core/secret_vault.py`, `core/vault/vault.py`, `core/vault_client.py`, `core/benchmarks/vault.py` |
| Approvals | `core/authority/approvals.py` + `core/cryptographic_approvals.py` | `core/approvals.py`, `core/approval_binder.py`, `core/approval_revocation.py` |
| Workflow Engine | `core/ports/workflow.py` (Temporal vs DBOS ADR in Step 4) | `core/temporal/adapter.py` (local loop), `core/automation_fabric/kestra_adapter.py` |
