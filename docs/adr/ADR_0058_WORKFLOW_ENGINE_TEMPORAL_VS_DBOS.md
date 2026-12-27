# ADR-0058: Business Workflow Engine — Temporal vs DBOS

- **Status:** `ACCEPTED — DBOS Transact 3.9.0` (prior status: `PROPOSED — OWNER DECISION REQUIRED`)
- **Date:** 2026-12-26 (accepted 2026-12-27 in PR #97)
- **Port Contract:** `core/ports/workflow.py` (`WorkflowEnginePort`) — swappable without Kernel changes.
- **Pinned Library:** `dbos==3.9.0` (MIT License, PyPI release `2026-12-18T16:52:47Z`, Python `>=3.10`, zero `orjson` dependency; see `requirements/dbos.txt`).
- **Incremental Cost:** `$0` beyond the existing PostgreSQL 16 database (no Temporal cluster, no DBOS Cloud required).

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
