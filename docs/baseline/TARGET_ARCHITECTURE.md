# ZONATA — Target Architecture

**Base:** `main` at `ce2516e` | **Date:** 2026-12-26 | **Unchanging Product Decisions:**
1. **Hybrid deployment** (control, data, and execution planes separated).
2. **Human owner is the final authority** (AI text is never approval or signature).
3. **Industry-neutral core** with versioned industry/jurisdiction packages (`packs/`).

## Modular Monolith & Engine Consolidation (Step 1 Goal)

- Split `api_server.py` (`12,751` lines) into domain route modules behind captured contract tests, keeping routes and response shapes identical.
- **One canonical implementation per responsibility** behind stable internal contracts (`core/ports/`):
  - Model Inference → `core/ports/llm.py` (`LLMGatewayPort`) + `core/llm_runtime.py`
  - Agent Runtime → `core/ports/agent_runtime.py` (`AgentRuntimePort`)
  - Business Workflow → `core/ports/workflow.py` (`WorkflowEnginePort`, ADR: Temporal vs DBOS before Step 4)
  - Tool Execution & Co-worker → `core/action_gateway.py` + `core/coworker/`
  - Identity & Authorization → `core/identity/` + `core/policy_engine_v2.py` + `core/authority/`
  - Secrets → one unified Vault port (retiring duplicate vault modules with shims)
  - Agent Factory → one canonical factory (`agent_factory/` + `core/agent_spec/`)
  - Memory & Knowledge → `core/memory_governance.py`
  - Evidence → `core/evidence_ledger.py` (Merkle, provenance, off-host copy)
  - Integration Fabric → `core/connectors/` + `core/automation_fabric/` + `core/mcp/`

## Plane Separation (Hybrid Target)

```mermaid
flowchart LR
  Owner["Human Owner (UI / Phone)"] --> Control["Control Plane (API, Governance, Approvals, CEO)"]
  Control --> Data["Data Plane (PG16 RLS, Object Storage, Evidence, Memory)"]
  Control --> Exec["Execution Plane (Sandboxed Workers, Browser, Terminal, Connectors)"]
  Exec --> External["External APIs / MCP / Web (Policy + Approval + Kill Switch)"]
```

- **State Ownership (Step 4):**
  - Workflow engine = durable business process state
  - LangGraph = cyclic reasoning checkpoints (PG checkpointer)
  - Google ADK = hierarchical specialist teams
  - Kernel (`ActionGateway` + `EvidenceLedger`) = authority, grants, and business truth
