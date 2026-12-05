# Step 12 Phase 2 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-024` (unsigned)

## What changed
- **Model registry single source.** `core/model_catalog.py` now also holds
  `HERMES_MODEL_NAME`, `MODEL_ALIASES`, `resolve_model_id()`, and
  `registry_snapshot()` (approved models + pricing + defaults + aliases, no
  secrets). `claude-3-7-sonnet` and `hermes-3-llama-3.1-8b` are registered;
  `hermes-3-llama-3.1` resolves to the canonical `-8b` id.
- **Coworker IDs reconciled.** `core/coworker/hermes_agent_v3.py` and
  `core/coworker/contracts_v3.py` import `HERMES_MODEL_NAME` instead of
  hardcoding `hermes-3-llama-3.1-8b`.
- **Registry endpoint.** `GET /api/models` (authenticated) returns
  `registry_snapshot()`; it carries no credentials or endpoints.
- **Live probe.** `core/llm/live_probe.py` performs one real inference
  (`pong`) against the configured provider, or returns `UNVERIFIED` when no
  key/endpoint exists. `scripts/live_llm_probe.py` writes
  `docs/reports/LIVE_LLM_PROOF.json`. Credentials are redacted from failures.
- **CI.** `ci-step12.yml` job `phase2-model-registry-and-live-probe` runs the
  contracts and the probe (provider secrets optional; no secret → UNVERIFIED).

## Commands and real output
```
python3 -m pytest tests/test_step12_p2_models.py -q
→ 6 passed

python3 -m pytest tests/test_coworker_runtimes_hermes_openclaw.py \
  tests/test_step11_p2_brain_factory.py tests/test_capability_truth_and_planner.py -q
→ 30 passed

env -i PATH="$PATH" HOME="$HOME" python3 scripts/live_llm_probe.py
→ {"status": "UNVERIFIED", "provider": "gemini", "model": "gemini-1.5-flash", ...}
```

## Verification limits (honest)
- **Live call not proven here:** no provider key is configured on the Termux
  host, so the artifact is `UNVERIFIED`, not a fake `VERIFIED`. CI with a
  provider secret performs the real call; a key present but failing yields
  `FAILED` (CI fails visibly).
- The registry endpoint is authenticated by the existing `/api/` auth gate; it
  is not exposed publicly.

## Owner actions
1. Add a provider API key as a CI secret to turn `UNVERIFIED` into a real
   `VERIFIED` proof.
2. Sign or reject `fix-024`.
3. Confirm which provider/model is the production default
   (`ZONATA_DEFAULT_MODEL_PROVIDER` / `ZONATA_DEFAULT_MODEL_NAME`).
