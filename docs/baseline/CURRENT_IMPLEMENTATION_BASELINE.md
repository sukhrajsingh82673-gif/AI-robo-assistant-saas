# ZONATA — Current Implementation Baseline (Step 0)

- **Audit Base Commit:** `ce2516ea9001da066e48b532dabfc56729e89af9` (`main`, PR #74)
- **Audit Branch Stack:** `step0/pr1-governance-rules` (`2549f51`, PR #75) → `step0/pr2-staging-migration-release` (`4d92759`, PR #76) → `step0/pr3-baseline-audit-docs` (this PR, zero source changes)
- **Audit Date:** 2026-12-26
- **Environment:** `LOCAL` (Termux ARM64 Linux, static + SQLite test inspection; **no live staging, PG16, or provider keys claimed verified**)

## Repository Inventory

- `api_server.py`: `12,751` lines (monolithic HTTP API + static UI server)
- `core/`: `901` Python modules across ~95 subpackages
- `tests/`: `350` `test_*.py` files
- `migrations/pg/`: `51` forward PostgreSQL SQL migrations (excl. `*.down.sql`)
- `packs/`: `11` directories (`brand`, `compliance_and_risk`, `hire_to_retire`, `industries`, `jurisdictions`, `lead_to_cash`, `plan_to_deliver`, `procure_to_pay`, `record_to_report`, `regions`, `support_to_resolution`)
- `deploy/`: `compose`, `free_tier`, `scripts`, `terraform`
- `k8s/`: `17` manifests (`00-namespace.yaml`..`16-edge-waf-gateway.yaml`)
- `security/public_routes.json`: `43` explicitly allow-listed public routes
- `docs/reports/GAP_REGISTER.md`: `187` open/non-live items (`103` launch-blocking, `84` non-blocking)
- `security/fix_requests/`: `88` fix requests (`38` strictly signed, `50` awaiting external OpenCode review + owner signature)
- `security/OWNER_BETA_ATTESTATION.md`: present (`1,489` bytes), **protected and untouched**

## Capability Truth Matrix

Status enums: `IMPLEMENTED_VERIFIED`, `IMPLEMENTED_UNVERIFIED`, `PARTIAL`, `DOCUMENTED_ONLY`, `NOT_IMPLEMENTED`, `BROKEN`, `DUPLICATED`, `DEPRECATED`, `UNKNOWN`.
Maturity scale: `M0` (none) → `M1` (stub/design) → `M2` (local/mocked) → `M3` (integrated/sandbox) → `M4` (staging-proven) → `M5` (pilot/GA evidence).

| Capability | Status | Maturity | File / Symbol | Endpoint / Table | Test | Notes |
|---|---|---|---|---|---|---|
| Git PR review workflow (`GEMINI.md`) | `IMPLEMENTED_VERIFIED` | M2 | `GEMINI.md:10-28` | N/A | `tests/test_preservation_step10.py` | Fixed in PR #75 (`2549f51`); replaces direct push-to-`main` |
| Readiness & liveness probes | `IMPLEMENTED_VERIFIED` | M2 | `core/baseline/health.py:28,61` (`check_liveness`, `check_readiness`) | `/healthz`, `/livez`, `/readyz` | `tests/test_staging_readiness_auth_and_migrations.py` | Read-only migration check on `/readyz`; live Render probe `NOT_VERIFIED` |
| PG16 migration runner & release step | `IMPLEMENTED_UNVERIFIED` | M2 | `migrations/pg_runner.py:168` (`apply_pending_migrations`), `api_server.py:12572-12599`, `scripts/integration_migrate.py:29` | `schema_migrations_pg` | `tests/test_step0_migration_release.py`, `tests/test_staging_readiness_auth_and_migrations.py` | Bounded timeouts + `ZONATA_SKIP_STARTUP_MIGRATIONS` added in PR #76; live PG16 test skipped locally |
| Action Gateway | `PARTIAL` | M2 | `core/action_gateway.py:63` (`ZonataActionGateway`) | Command/action/grant tables | `tests/test_step2_wired_execution.py` | Step 2 policy, full kill-switch scopes, persisted grants & tenant check wired in Part B PR 1; 45 legacy outbound sites still unmigrated (see `PR75_94_WIRING_AUDIT.md`) |
| Step 2–20 standalone modules (PRs #82–#94) | `PARTIAL` | M1–M2 | See `docs/baseline/PR75_94_WIRING_AUDIT.md` | N/A | `tests/test_step*.py` | 15 modules remain `TEST_ONLY` (marked `PARTIAL`, never `IMPLEMENTED`) until wired into live routes/adapters |
| Policy Engine V2 | `IMPLEMENTED_UNVERIFIED` | M2 | `core/policy_engine_v2.py:63` (`PolicyEngineV2`) | Policy tables | `tests/test_v4_policy_lineage_and_dlp.py` | Needs unified decision matrix + negative tests (Step 2) |
| Cryptographic Approvals | `IMPLEMENTED_UNVERIFIED` | M2 | `core/cryptographic_approvals.py:28-55`, `core/approvals.py`, `core/approval_binder.py`, `core/approval_revocation.py` | Approval tables | `tests/test_v4_enterprise_invariants.py` | Multiple approval files to consolidate (Step 1) |
| Evidence Ledger (Merkle) | `IMPLEMENTED_UNVERIFIED` | M2 | `core/evidence_ledger.py:27` (`EvidenceLedger`) | `storage/evidence/audit_ledger.jsonl` + DB ledger | `tests/test_always_on_baseline.py` | Off-host copy & trusted time not proven (Step 2) |
| Kill Switch Matrix | `IMPLEMENTED_UNVERIFIED` | M2 | `core/killswitch_matrix.py:30` (`KillSwitchMatrix`) | Kill-switch state | `tests/test_clean_production_mode.py` | Needs full 10-scope drill with AI down (Step 2) |
| Unified LLM Gateway & Runtime | `IMPLEMENTED_UNVERIFIED` | M2 | `core/ports/llm.py:144` (`LLMGatewayPort`), `core/llm_runtime.py:252` (`LLMRuntime`) | `llm_usage_ledger`, `llm_model_catalogue`, `llm_rate_limit_windows`, `llm_deferred_queue`, `llm_model_eval_scores` | `tests/test_prompt04_llm_gateway.py`, `tests/test_llm_gateway.py` | Live provider keys `NOT_CONFIGURED` locally |
| Legacy `model_gateway*.py` / routers | `DEPRECATED` | M1 | `core/model_gateway.py`, `core/model_gateway_v4.py`, `core/model_router_v6.py`, `core/cognitive_model_router.py` | Legacy tables | `tests/test_company_os.py:47`, `tests/test_v4_enterprise_invariants.py:18` | Zero runtime imports in `api_server.py` or `core/` production paths; referenced only in guard list (`core/ports/llm.py:39-40`), `tests/schema_bootstrap.py:39`, and legacy tests |
| LangGraph Adapter | `PARTIAL` | M1 | `core/langgraph/adapter.py:59-79` (`LangGraphRuntimeAdapter.probe`) | Encrypted checkpointer | `tests/test_step4*` | Import probe only; executes `local_cyclic_loop` (`PortStatus.SANDBOX`, `live: False`) |
| Google ADK Adapter | `PARTIAL` | M1 | `core/adk/adapter.py:52-79` (`GoogleADKRuntimeAdapter.probe`) | ADK session store | `tests/test_step4*` | Import probe only; executes `local_coordinator_not_adk_runner` (`PortStatus.SANDBOX`, `live: False`) |
| Temporal Adapter | `PARTIAL` | M1 | `core/temporal/adapter.py:54-82` (`TemporalRuntimeAdapter.probe`) | Local workflow records | `tests/test_step4*` | Import probe only; executes `local_orchestration_not_temporal_client` (`PortStatus.SANDBOX`, `live: False`) |
| Workflow Engine Port | `PARTIAL` | M1 | `core/ports/workflow.py:61,75,177` (`WorkflowEnginePort`, `LocalWorkflowEngine`) | Local state | `tests/test_step4*` | No live Temporal or DBOS runtime configured |
| Wave-1 Enterprise Connectors | `BROKEN` | M1 | `core/connectors/wave1/{quickbooks,salesforce,sap_s4hana,servicenow,slack,snowflake,workday}.py` | Fixtures `wave1_replays.json` | replay tests | Live mode returns `{}` after `verify_live_configured()` on lines 19 (and 26 for quickbooks/salesforce/sap_s4hana) |
| Agent Factories | `DUPLICATED` | M2 | `agent_factory/`, `core/agent_factory_runtime.py`, `core/agent_factory_v2.py`, `core/coworker/agent_factory_v2.py`, `core/coworker/template_factory.py`, `core/employee_factory_v7.py`, `core/enterprise_agent_factory.py`, `core/factory_integration.py`, `core/tool_factory_v2.py`, `zonata/agent_factory.py` | Agent factory tables | `tests/test_step11_p2_brain_factory.py` | Must consolidate to one canonical factory (Step 1 & Step 8) |
| Secret Vaults | `DUPLICATED` | M2 | `core/secret_vault.py:29` (`SecretVault`), `core/vault/vault.py:60` (`OriginBoundSecretVault`), `core/vault_client.py:56` (`HashiCorpVaultClient`), `core/benchmarks/vault.py:26` (`BenchmarkVault`) | Vault tables | `tests/test_prompt06_adversarial.py` | Must unify secret Vault behind one port (Step 1 & Step 3) |
| Company Memory & Governance | `PARTIAL` | M2 | `core/memory.py:28` (`OrganizationalMemory`), `core/memory_governance.py:55` (`MemoryGovernanceGateway`) | Memory tables | unit tests | Permission-aware cross-layer retrieval & citation tests pending (Step 7) |
| Unknown Outcome & Outbox | `IMPLEMENTED_UNVERIFIED` | M2 | `core/unknown_outcome_engine.py:47`, `core/transactional_outbox.py:17` | Outbox tables | `tests/test_always_on_baseline.py` | Crash-injection & multi-day approval wait drill pending (Step 4) |
| Company Setup & Onboarding | `PARTIAL` | M2 | `core/company_setup/profile.py:42`, `core/onboarding/` | Company tables | `tests/test_prompt07_prove_it.py` | Live provisioning & social publishing not verified (Step 10) |
| Public API & Auth Allow-List | `IMPLEMENTED_UNVERIFIED` | M2 | `security/public_routes.json` (`43` routes), `api_server.py` | Auth/session tables | `tests/test_staging_readiness_auth_and_migrations.py` | Live staging auth sweep pending |
| `docs/baseline/` truth suite | `IMPLEMENTED_VERIFIED` | M2 | `docs/baseline/*.md` (9 files) | N/A | N/A | Created in Step 0 PR 3 (this PR) |
| Real 24x7 Staging / Production | `NOT_IMPLEMENTED` | M0 | `render.yaml:16` (`plan: free`) | Render + Neon | N/A | Render free tier sleeps after 15 idle minutes; paid hosting required before Step 4 |

## Confirmation of Step 0 Item 4 Claims

1. **LangGraph, `google.adk`, and `temporalio` are only import probes:** **CONFIRMED.** All three adapters only perform `import` probes and return `PortStatus.SANDBOX` with `live: False` (`core/langgraph/adapter.py:59-79`, `core/adk/adapter.py:52-79`, `core/temporal/adapter.py:54-82`).
2. **`core/connectors/wave1` live mode returns `{}`:** **CONFIRMED.** Every wave-1 connector returns `{}` after `self.verify_live_configured()` (`quickbooks.py:19,26`, `salesforce.py:19,26`, `sap_s4hana.py:19,26`, `servicenow.py:19`, `slack.py:19`, `snowflake.py:19`, `workday.py:19`).
3. **Several agent factories and vaults exist:** **CONFIRMED.** 9 factory files + `agent_factory/` package, and 4 vault modules (`core/secret_vault.py`, `core/vault/vault.py`, `core/vault_client.py`, `core/benchmarks/vault.py`).
4. **`core/model_gateway*.py` are unused in production:** **CONFIRMED.** Zero runtime imports in `api_server.py` or `core/` production paths; only referenced by the guard list in `core/ports/llm.py:39-40`, `tests/schema_bootstrap.py:39`, and legacy tests.
