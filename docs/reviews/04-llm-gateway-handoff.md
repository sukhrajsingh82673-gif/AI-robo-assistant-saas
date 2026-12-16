# Prompt 04 — LLM Gateway Handoff

- **Branch:** `llm-gateway` (created from `main` at `1a09b9b`)
- **Date:** `2026-12-16`
- **Fix Request:** `security/fix_requests/fix-075.md` (`owner_signature.signed: false`, `status: PENDING_EXTERNAL_OPENCODE_REVIEW`)
- **Live Hosting Checks (B1–B3):** `UNVERIFIED_ON_REAL_HOST` (requires staging deployment + TEST tenant + live free OpenRouter key)

## 1. Existing State Verified Before Implementation
- `core/ports/llm.py` already served as the multi-provider gateway port with circuit breaker, endpoint SSRF policy, and credential policy validation, plus an `openrouter` dispatch branch using `OPENROUTER_API_KEY` and `OPENROUTER_BASE_URL`.
- `core/llm_runtime.py` already drove runtime completions, Settings V2 secret/config resolution, daily/monthly token caps, free-only model checks, and `llm_usage_ledger` persistence.
- `core/model_gateway.py`, `core/model_gateway_v4.py`, `core/model_router_v6.py`, and `core/cognitive_model_router.py` existed as overlapping legacy routers (`core/ceo_conversation_engine.py` imported `ModelRouterV6`, `core/adversarial_suite.py` imported `ModelSecurityException` from `core/model_gateway_v4.py`, and `core/model_router_v6.py` imported from `core/model_gateway_v4.py`).
- `core/model_catalog.py` returned a hardcoded catalog snapshot (`registry_snapshot()`).
- `core/llm/typed_output.py` (`parse_and_validate`, `LLMOutputValidationError`), `core/llm/live_probe.py`, `core/llm/budget.py`, `core/llm/policy.py`, `evals/`, and `api_server.py` routes `/api/llm/test`, `/api/llm/chat`, `/api/llm/status`, `/api/llm/usage`, and `/internal/tick` already existed.

## 2. Live Facts Verified (Rule 10 — `checked_on: 2026-12-16`)
Stored in `core/llm/openrouter_facts.py` (`CHECKED_ON = "2026-12-16"`):
- **Free model variants (`https://openrouter.ai/docs/guides/routing/model-variants/free`, HTTP 200):** IDs ending `:free` plus Free Models Router `openrouter/free`.
- **Rate & daily limits (`https://openrouter.ai/docs/api/reference/limits`, HTTP 200):** `20` requests/minute; `50` requests/day if fewer than 10 credits purchased (`free_model_daily_requests`), `1,000` requests/day if `>= 10` credits purchased.
- **Privacy / confidentiality (`https://openrouter.ai/docs/faq`, HTTP 200):** OpenRouter docs specify default non-logging/exclusion toggles without separate confidential isolation guarantees for free tiers, so all free OpenRouter models are classified `NON_CONFIDENTIAL` and refused for `REAL` tenant data.
- **Model catalogue (`https://openrouter.ai/api/v1/models`, HTTP 200):** Verified `473` live models (`14` free variants) on `2026-12-16`.

## 3. Architecture & Changes Delivered
- **Single Routing Authority (`D9`):** Consolidated all routing onto `core/ports/llm.py` (`llm_gateway`, `routing_authority_report`) + `core/llm_runtime.py` (`llm_runtime`). Rewired `core/ceo_conversation_engine.py` (`llm_gateway`) and `core/adversarial_suite.py` (`ModelSecurityException` from `core.ports.llm`); removed cross-imports from `core/model_router_v6.py`; marked `core/model_gateway.py`, `core/model_gateway_v4.py`, `core/model_router_v6.py`, and `core/cognitive_model_router.py` as `retired=True` (`replaced_by="core.ports.llm.llm_gateway"`).
- **L1 OpenRouter Rate Limiting, Queueing & 429 Handling (`core/llm/rate_limit.py`, `core/llm_runtime.py`, `core/ports/llm.py`):**
  - Reads key from Settings secret `ai_openrouter_api_key` with `OPENROUTER_API_KEY` env fallback.
  - Per-API-key (non-reversible SHA-256 hash) RPM (`20`) and UTC-day (`50`/`1000`) bucket (`llm_rate_limit_windows`). Queues background work (`allow_queue=True`) to `llm_deferred_queue` (`202 RATE_LIMITED_QUEUED`) and drains it via `/internal/tick` (`drain_deferred_queue`).
  - Handles HTTP 429 with `Retry-After` + jitter backoff and fails cleanly with `FREE_QUOTA_EXHAUSTED` and `reset_at=None` (never invents a reset timestamp).
  - Enforces free-only guard (`ai_model_cost_mode = free_only`: only `:free` suffixes or `openrouter/free` permitted) and passes optional `HTTP-Referer` / `X-Title` headers from Settings.
  - Redacts secret literals and token patterns (`redact_secret_values`) from errors, responses, and rate-limit records.
- **L2 Live Provider Catalogue Sync (`core/llm/catalogue_sync.py`, `core/model_catalog.py`, `api_server.py`):**
  - Supports OpenRouter, Gemini, OpenAI-compatible, Anthropic, and Ollama list endpoints (`POST /api/llm/catalogue/sync`, `GET /api/llm/catalogue`, and daily `/internal/tick` via `sync_due_catalogues`).
  - Stores context length, input/output per-1M pricing, `supported_parameters`, `capabilities`, `source_url`, and `checked_on`; marks vanished models `RETIRED`.
  - `core/model_catalog.py:registry_snapshot()` overlays live DB catalogue rows instead of serving a static-only list.
- **L3 Task Capability Requirements, Evals & Typed Output (`core/llm/evaluator.py`, `core/llm_runtime.py`, `api_server.py`):**
  - Enforces `TASK_CAPABILITY_REQUIREMENTS` per task class, runs golden-set eval probes (`POST /api/llm/evaluate`, `GET /api/llm/evaluations`) returning `"not_evaluated"` until scored, and runs `chat_structured` via `core/llm/typed_output.py` (one repair retry, then visible failure `HTTP 422 TYPED_OUTPUT_VALIDATION_FAILED` on `/api/llm/chat` when `structured_fields` is supplied).
- **L4 Data Class Firewall (`core/ports/llm.py`, `core/llm_runtime.py`, `core/settings/definitions.py`):**
  - Enforces `ai_tenant_data_class` (`TEST` vs `REAL`): blocks free or `NON_CONFIDENTIAL` models for `REAL` data (`403 DATA_CLASS_POLICY_BLOCKED` naming `ai_tenant_data_class`) and seals each refusal to `EvidenceLedger`.
  - Updated `ai_tenant_data_class` description & UI banner explaining free tiers are for `TEST` data only.
- **L5 & L6 Settings, Providers, Thinking Budget & UI (`core/settings/*`, `web/ura_settings.js`, `tests/settings_control_centre_ui_test.js`):**
  - Added provider URL/header/rate-limit settings and per-task-class `ai_thinking_budget_*` settings (all wired in `ENFORCED_BY` and `BEHAVIOUR_TESTED_BY`, keeping `NOT_APPLIED_BASELINE_MAX = 159`).
  - Planning/reasoning requests with non-zero thinking budget execute `plan -> act -> self_critique -> verify` on reasoning-capable models and record `thinking_tokens` + `thinking_budget` in `llm_usage_ledger`.
  - Settings UI (`web/ura_settings.js`) hydrates model pickers from `/api/llm/catalogue`, highlights `RETIRED` configured models, adds **Refresh model catalogue** + **Evaluate free models** actions, and displays the `TEST`/`REAL` privacy notice.

## 4. Database Migrations & Rollback
- **SQLite / Common:**
  - Apply: `migrations/common/0047_step12_p4_llm_gateway.sql`
  - Rollback: `migrations/common/0047_step12_p4_llm_gateway.down.sql`
- **PostgreSQL 16 (with Forced RLS on `llm_deferred_queue` & `llm_model_eval_scores`):**
  - Apply: `migrations/pg/0047_step12_p4_llm_gateway.sql` (wired into `.github/workflows/ci.yml` PG16 job alongside `tests/test_prompt04_llm_gateway.py`)
  - Rollback: `migrations/pg/0047_step12_p4_llm_gateway.down.sql`

## 5. Verification Evidence
- **Failing-first run (before Prompt 04 gateway/routes implementation):** `pytest -v tests/test_prompt04_llm_gateway.py` -> `9 failed` (`exit 1`).
- **Prompt 04 HTTP Acceptance Suite (after edits):** `pytest -v tests/test_prompt04_llm_gateway.py` -> `9 passed` (`exit 0`).
- **Gateway, Truth, Ratchet, Settings V2 & Eval Regressions:**
  `pytest -v tests/test_fix074_settings_truth_and_export.py tests/test_settings_coverage_ratchet.py tests/test_step12_p2_models.py tests/test_llm_gateway.py tests/test_step11_p2_brain_factory.py tests/test_eval_harness.py` -> `32 passed` (`exit 0`).
- **Prompt 03 & Prompt 03b Settings Control Centre & UI Checks (`jsdom` desktop 1440x900 & phone 390x844):**
  - `pytest -q tests/test_prompt03_settings_control_centre.py tests/test_fix074_settings_truth_and_export.py tests/test_settings_coverage_ratchet.py` -> `16 passed` (`exit 0`, including `tests/settings_control_centre_ui_test.js` with Prompt 04 controls).
  - `pytest -q tests/test_prompt03b_settings_repairs_and_control.py` -> `8 passed` (`exit 0`).
  - `pytest -q tests/test_ui_shell_smoke.py` -> `1 passed` (`exit 0`).
- **Router & Company OS Regressions:** `pytest -q tests/test_company_os.py tests/test_v4_*.py tests/test_v6_*.py tests/test_gemma4_*.py` -> `77 passed` (`exit 0`).
- **Fix Lane & Generated Reports Freshness:**
  - `fix-075` (and `fix-074`) validate with `structural_errors: []`, `structural_valid: true`; `python3 scripts/check_generated_reports_fresh.py` -> `PASS`.
  - **Known Pre-Existing `main` Blocker (`1a09b9b` / `df75fea`):** `python3 scripts/reseal_baselines_for_fix_lane.py` refuses (`exit 1`) because `main` already contains Dependabot merges modifying `Dockerfile` (`fix-023`), `package.json` & `package-lock.json` (`fix-049`), and `requirements.txt` (`MISSING_FIX_REQUEST`) without a fix request. Consequently `test_preservation_step10` (`test_02`, `test_05`) and `test_step10b_fix_lane` (`test_01`) remain red until either `main` Dependabot hashes are remediated/resealed or `fix-075` is signed and resealed after resolving those 4 files.
- **Frontend & Python Syntax Build:** `npm run build` -> `exit 0`.

## 6. Acceptance Test Results
| # | Test | Result | Evidence / Notes |
|---|---|---|---|
| D1 | No key configured -> `NOT_CONFIGURED` & CEO unreachable | PASS | `test_01_d1_unconfigured_key_returns_not_configured_and_ceo_reports_unreachable` |
| D2 | Catalogue sync fixture stores metadata & retires removed models | PASS | `test_02_d2_catalogue_sync_stores_metadata_and_retires_removed_model` |
| D3 | Free-only guard across fallback lists | PASS | `test_03_d3_free_only_guard_property_across_many_fallback_lists` |
| D4 | Simulated 429 backoff -> `FREE_QUOTA_EXHAUSTED`, no invented `reset_at` | PASS | `test_04_d4_simulated_429_backoff_and_free_quota_exhausted_no_invented_reset` |
| D5 | Rate limiter: 25 requests -> 20 sent, 5 queued & drained via `/internal/tick` | PASS | `test_08_d5_rate_limiter_25_requests_20_sent_5_queued_and_drained_by_tick` |
| D6 | `REAL` tenant + free model refused & logged to `EvidenceLedger` | PASS | `test_05_d6_real_tenant_free_model_refused_and_logged_to_evidence_ledger` |
| D7 | Changing `ai_model_summarising` switches model in ledger (+ L3/L6) | PASS | `test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output` |
| D8 | `"Test connection"` with bad key fails clearly, secret never echoed | PASS | `test_07_d8_test_connection_bad_key_fails_clearly_and_never_echoes_secret` |
| D9 | Single routing authority; retired routers listed & unimported | PASS | `test_09_d9_single_routing_authority_and_no_active_imports_of_retired_routers` |
| D10 | Full Prompt 04 regressions, UI checks & preservation contract | PARTIAL | Functional/UI/ratchet/truth regressions & `fix-075` structure PASS; `test_preservation_step10` (`test_02`, `test_05`) & `reseal` blocked by pre-existing `main` Dependabot commits + unsigned `fix-075` |
| B1 | Live: one call per task class with real free OpenRouter key | `UNVERIFIED_ON_REAL_HOST` | Run staging commands below with `TEST` tenant |
| B2 | Live: send requests until OpenRouter HTTP 429 | `UNVERIFIED_ON_REAL_HOST` | Run staging commands below with `TEST` tenant |
| B3 | Live: golden-set evaluation on 3 free models | `UNVERIFIED_ON_REAL_HOST` | Run staging commands below with `TEST` tenant |

## 7. Owner Next Actions (Staging Verification B1–B3 & Governance)
With a **TEST** tenant (`ai_tenant_data_class = TEST`, `ai_model_cost_mode = free_only`) and a real free OpenRouter API key stored via Settings (`POST /api/settings/v2/secrets`):
```bash
# 0. Sync live catalogue
curl -sS -X POST "$STAGING_URL/api/llm/catalogue/sync" \
  -H "Authorization: Bearer $TEST_OWNER_TOKEN" -H "Content-Type: application/json" \
  -d '{"provider":"openrouter"}'

# B1. One call per task class (recording latency_ms and model)
for tc in planning reasoning coding summarising extraction vision embeddings chat; do
  curl -sS -X POST "$STAGING_URL/api/llm/chat" \
    -H "Authorization: Bearer $TEST_OWNER_TOKEN" -H "Content-Type: application/json" \
    -d "{\"messages\":[{\"role\":\"user\",\"content\":\"Reply READY ($tc)\"}],\"task_class\":\"$tc\"}"
done

# B2. Send requests until hitting 20 RPM local queue or upstream 429
for i in $(seq 1 25); do
  curl -sS -X POST "$STAGING_URL/api/llm/chat" \
    -H "Authorization: Bearer $TEST_OWNER_TOKEN" -H "Content-Type: application/json" \
    -d "{\"messages\":[{\"role\":\"user\",\"content\":\"Probe #$i\"}],\"task_class\":\"chat\",\"allow_queue\":false}"
done

# B3. Evaluate 3 free models on chat/extraction
curl -sS -X POST "$STAGING_URL/api/llm/evaluate" \
  -H "Authorization: Bearer $TEST_OWNER_TOKEN" -H "Content-Type: application/json" \
  -d '{"task_class":"chat","models":["openrouter/free","meta-llama/llama-3.3-70b-instruct:free","deepseek/deepseek-r1:free"]}'
```
Then have OpenCode run independent read-only review (`docs/reviews/04-llm-gateway-review.md`), sign `security/fix_requests/fix-075.md`, push `llm-gateway`, and verify GitHub CI (including PostgreSQL 16).
