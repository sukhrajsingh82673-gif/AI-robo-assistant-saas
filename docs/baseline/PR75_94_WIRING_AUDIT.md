# PR #75–#94 Honest Wiring Audit, Outbound Side-Effect Status & Retarget Order

- **Audited Commit:** `36a3bee79c68cd745cc6a8c7caf0a62e319995a9` (`step16-20/pr1-packs-hybrid-commercial-evolution-gates`)
- **Date:** 2026-12-27
- **Rule:** Any module with zero production callers is **`TEST_ONLY`** (capability status **`PARTIAL`**, never `IMPLEMENTED`).

## 1. Module Wiring Status (PRs #75–#94)

| Module | Status | Production Callers | Notes / Older Module Overlap |
|---|---|---|---|
| `core/api/routes/health.py` | **WIRED** | `api_server.py:1360` (`dispatch_public_health_get`) | Active route handler for `/health`, `/healthz`, `/livez`, `/readyz`, `/api/v1/health`, `/api/v8/agent-factory/{health,ready}`. |
| `core/authority/grants.py` | **WIRED (in this PR)** | `core/action_gateway.py` (Part B PR 1) | Was `TEST_ONLY` at `36a3bee`; now persisted in `authority_grants` (PG16/SQLite) and enforced inside `ZonataActionGateway`. |
| `core/authority/autonomy_ladder_v2.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/authority/autonomy.py` + `core/autonomy_ladder.py` (`DUPLICATE` candidate). |
| `core/security/data_flow_matrix.py` | **TEST_ONLY** (`PARTIAL`) | `1` (`core/llm/policy_router.py`, also unused) | Overlaps `core/ai_data_firewall.py` / `core/model_data_firewall.py`. |
| `core/security/prompt_injection_guard.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/adversarial_suite.py` scanners. |
| `core/incident/response_engine.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/incident/playbooks.py`. |
| `core/work/missions.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/work/service.py` + `core/work/dag.py`. |
| `core/llm/policy_router.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/llm/policy.py` + `core/llm_runtime.py`. |
| `core/coworker/decision_router.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/coworker/decision_engine.py`. |
| `core/memory_layers.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/memory.py` + `core/memory_governance.py`. |
| `agent_factory/lifecycle_engine.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `agent_factory/domain/lifecycle.py`. |
| `core/ceo_brain/operating_loop.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/ceo_brain/` existing orchestration. |
| `core/company_setup/from_zero_gate.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/company_setup/` existing gates. |
| `core/departments/flow_contracts.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/finance/`, `core/sales/`, `core/marketing/`, `core/support/`. |
| `core/outcomes_brief.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/outcomes.py` + `core/company_metrics.py`. |
| `core/release/qualification_contracts.py` | **TEST_ONLY** (`PARTIAL`) | `0` | Overlaps `core/readiness/` + `core/evolution/`. |

## 2. Outbound Side-Effect Paths (Pre-Part-B Baseline = 48 Sites / 27 Modules)

All **48** baselined legacy `urlopen` sites bypassed `ActionGateway` at `36a3bee`.
- **Migrated to KillSwitchMatrix + gateway check in this PR (Part B PR 1):**
  - `core/saas_billing.py:262` (Stripe `_post`) → gated on `FINANCE` kill switch before `urlopen`.
  - `core/saas_billing.py:408` (Razorpay `_post`) → gated on `FINANCE` kill switch before `urlopen`.
  - `core/coworker/github_pr.py:65` (`_gh_request`) → gated on `INTEGRATION=github` + `EXTERNAL_COMMUNICATION` kill switch before `urlopen`.
- **Remaining unmigrated (`45` call sites / `25` modules — tracked in `docs/security/STEP2_OUTBOUND_SIDE_EFFECT_BASELINE.txt`):**
  - `core/browser_robot.py:48` (no ActionGateway)
  - `core/calendar_provider.py:108` (no ActionGateway)
  - `core/capability_probe.py:54,173` (health probe, no ActionGateway)
  - `core/connectors.py:272` (no ActionGateway)
  - `core/coworker/adapters/hermes_adapter.py:46,96` (no ActionGateway)
  - `core/coworker/adapters/opencloud_adapter.py:48,85,149` (no ActionGateway)
  - `core/coworker/controllers/api_controller.py:61` (no ActionGateway)
  - `core/coworker/decision_engine.py:394` (no ActionGateway)
  - `core/coworker/fleet/node_agent.py:121,155` (no ActionGateway)
  - `core/coworker/hermes_agent_v3.py:202,275` (no ActionGateway)
  - `core/coworker/local_inference_adapter.py:433,527,578,702` (no ActionGateway)
  - `core/coworker/opencloud_engine.py:142,206` (no ActionGateway)
  - `core/coworker/providers/api_mcp_provider.py:120,130,148,164,251` (no ActionGateway)
  - `core/coworker/providers/openclaw_provider.py:158,186,216,255` (no ActionGateway)
  - `core/coworker/providers/playwright_provider.py:115` (no ActionGateway)
  - `core/coworker/providers/web_scraping_family.py:569` (no ActionGateway)
  - `core/coworker/runtimes/browser_runtime.py:120` (no ActionGateway)
  - `core/neon_ai_gateway.py:80,107` (no ActionGateway)
  - `core/neon_auth.py:51,80` (no ActionGateway)
  - `core/neon_data_api.py:57` (no ActionGateway)
  - `core/neon_functions.py:65` (no ActionGateway)
  - `core/offhost_backup_replicator.py:128` (no ActionGateway)
  - `core/readiness/lifecycle.py:219` (no ActionGateway)
  - `core/universal_terminal/verification_engine.py:109` (no ActionGateway)
  - `core/ura_assistant_web.py:149,197` (no ActionGateway)

## 3. PR #75–#94 Base Branches & Safe Retarget-to-`main` Order

Linear stack: merge **bottom-up** only after OpenCode review; after each PR merges into `main`, retarget the next PR's base branch to `main`:

1. `#75` (`step0/pr1-governance-rules` → `main`)
2. `#76` (`step0/pr2-staging-migration-release` → `#75`, retarget to `main` after #75 merges)
3. `#77` (`step0/pr3-baseline-audit-docs` → `#76`)
4. `#78` (`step1/pr1-duplication-audit-and-route-contracts` → `#77`)
5. `#79` (`step1/pr2-ports-and-import-boundaries` → `#78`)
6. `#80` (`step1/pr3-engine-consolidation-shims` → `#79`)
7. `#81` (`step1/pr4-api-server-route-extraction` → `#80`)
8. `#82` (`step2/pr1-sovereign-governance` → `#81`)
9. `#83` (`step3/pr1-security-privacy-trust` → `#82`)
10. `#84` (`step4/pr1-durable-missions-and-adr` → `#83`)
11. `#85` (`step5/pr1-model-gateway-policy-routing` → `#84`)
12. `#86` (`step6/pr1-coworker-router-recovery-playbooks` → `#85`)
13. `#87` (`step7/pr1-permissioned-memory-layers` → `#86`)
14. `#88` (`step13/pr1-fix-wave1-not-implemented` → `#87`)
15. `#89` (`step8/pr1-agent-factory-lifecycle` → `#88`)
16. `#90` (`step9/pr1-ai-ceo-workforce` → `#89`)
17. `#91` (`step10/pr1-company-from-zero` → `#90`)
18. `#92` (`step11-12/pr1-department-packages` → `#91`)
19. `#93` (`step14-15/pr1-outcomes-and-owner-ux` → `#92`)
20. `#94` (`step16-20/pr1-packs-hybrid-commercial-evolution-gates` → `#93`)

## 4. Recorded Owner Direction for Next PR (NOT built here)

- **ADR-0058 choice:** **DBOS** behind `WorkflowEnginePort` (verify latest stable version & licence, pin before adding).
- **LangGraph** with PostgreSQL checkpointer for reasoning.
- **Google ADK** only for long multi-agent specialist teams.
- One owner per piece of state; all tools pass through `ActionGateway`.

## 5. `orjson==3.13.0` Status

- Pinned **only** in `requirements/agents.txt:558` (NOT in `requirements/core-pydantic2.txt`, which `Dockerfile` installs).
- **No fixed release exists** — not bumped or downgraded here.
- Must remain out of production images until LangGraph evaluation reports exact transitive dependents and owner approves replacement vs reviewed fork.
