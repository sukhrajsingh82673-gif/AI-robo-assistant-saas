# ADR-0058: Business Workflow Engine — Temporal vs DBOS

- **Status:** `PROPOSED — OWNER DECISION REQUIRED` (Step 4)
- **Date:** 2026-12-26
- **Port Contract:** `core/ports/workflow.py` (`WorkflowEnginePort`) — swappable without Kernel changes.

## Context

`core/temporal/adapter.py` is currently an import probe running a local loop (`PortStatus.SANDBOX`, `live: False`). Before running real durable missions in staging/production (and paying for always-on hosting), the owner must choose the business workflow engine.

## Comparison

| Dimension | Temporal (spec choice) | DBOS Transact (MIT library) |
|---|---|---|
| Licence | MIT | MIT |
| Extra servers | Separate Temporal cluster (frontend, history, matching, worker) + Postgres/Cassandra | **None** — stores workflow state inside existing PostgreSQL 16 |
| Hosting cost (staging) | Higher (Temporal Cloud ~$25+/mo min or self-hosted cluster RAM/CPU) | **~$0 incremental** beyond existing PG16 instance |
| Replay & determinism | Battle-tested deterministic event history replay | Postgres-backed step checkpoint replay |
| Versioning | First-class worker/workflow versioning & patch APIs | Code-version / migration-driven |
| Years-long waits | First-class timers & signals | Durable Postgres sleep/recv timers (good; less battle-tested at multi-year scale) |
| Hybrid / customer-hosted | Heavier operational footprint on customer servers | Lightest footprint (single PG16 DB the customer already runs) |
| Ecosystem & maturity | Industry standard for durable execution | Younger; simpler for Python+PG16 stacks |

## State Ownership Separation (Unchanged Either Way)

- **Workflow engine** (`WorkflowEnginePort`): durable business process state
- **LangGraph** (`core/langgraph/`): cyclic reasoning checkpoints (PG checkpointer)
- **Google ADK** (`core/adk/`): hierarchical specialist teams
- **Kernel** (`core/action_gateway.py` + `core/evidence_ledger.py`): authority, grants, business truth

## Recommendation & Next Action

**Owner must decide** before Step 4 production wiring:
- Choose **DBOS** if minimizing infrastructure cost & hybrid footprint on PG16 is top priority.
- Choose **Temporal** if multi-year waits, rich workflow versioning, and standard replay tooling justify running/paying for a Temporal cluster.
