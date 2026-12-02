# Step 11 Phase 2 — Unified Model Gateway Authority

## Single Authority Decision

`core/ports/llm.py` (`LLMGatewayPort` singleton `llm_gateway`) is the single model gateway authority across ZONATA / URA.

All model execution, provider discovery, tenant data-residency & PII DLP enforcement, credential & endpoint policy validation, spend-cap metering, circuit breaking, and structured output verification converge on `core/ports/llm.py`.

## Consolidated Modules

| Legacy Module | Status | Delegation Strategy | Why Kept |
|---|---|---|---|
| `core/ports/llm.py` | **AUTHORITY** | Owns `DEFAULT_TIER_PROVIDER_CHAIN`, `list_supported_providers`, `validate_credential_material`, `validate_endpoint_policy`, `discover_models`, `evaluate_replacement`, `generate_with_provider`, and strict `probe()` honesty. | Primary port registered in `port_registry`. |
| `core/llm_runtime.py` | Consolidated (`uses_unified_gateway=True`) | Removes silent Pollinations default egress in `staging`/`production`, reports `NOT_CONFIGURED` cleanly, and validates custom endpoints through `llm_gateway.validate_endpoint_policy`. | Preserves synchronous HTTP runtime for lightweight free local/edge chat callers. |
| `core/model_gateway.py` | Consolidated (`uses_unified_gateway=True`) | Validates tenant policy through `core/llm/policy.py` (`tenant_model_policy.validate_dispatch`) and updates default model catalog to `claude-sonnet-5-5` / `gpt-5` / `gemini-2.5-flash`. | Backward compatibility with Step 2 billing & telemetry tests. |
| `core/model_gateway_v4.py` | Consolidated (`uses_unified_gateway=True`) | Enforces `tenant_model_policy.validate_dispatch` and current model IDs alongside `model_data_firewall`. | Backward compatibility with V4 gateway tests. |
| `core/model_router_v6.py` | Consolidated (`uses_unified_gateway=True`) | Aligns catalog to current models while preserving `ModelRouteDecision` sovereignty routing. | Backward compatibility with V6 router tests. |
| `core/cognitive_model_router.py` | Consolidated (`uses_unified_gateway=True`) | Marks gateway unification and preserves Gemma 4 executive routing & fail-safe circuit breakers. | Backward compatibility with Gemma 4 Master Spec tests. |

## Security & Privacy Rules Enforced

1. **Zero silent third-party egress:** In `staging`/`production` (or strict auth), `embedded_free` (Pollinations) is blocked from `resolve_config`, `_ordered_attempts`, `status()`, and `probe()`.
2. **No consumer web-session leakage:** `validate_credential_material` rejects `sk-ant-sid`, `sessionkey=`, and cookie credentials; `validate_endpoint_policy` rejects consumer chat hosts (`claude.ai`, `chatgpt.com`, `gemini.google.com`, `grok.com`).
3. **Supported providers:** `anthropic`, `openai`, `google` (`gemini`), `xai`, `openrouter`, `openai_compatible`, `ollama`, `vllm`, `llamacpp`.
4. **Tier model evaluation:** `discover_models()` queries provider APIs or verified catalog; `evaluate_replacement()` verifies against minimum task-tier thresholds before promoting any model into `llm_model_registry`.
