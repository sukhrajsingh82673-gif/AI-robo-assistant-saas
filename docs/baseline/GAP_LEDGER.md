# ZONATA — Baseline Gap Ledger (Step 0)

Authoritative machine-generated launch gap count lives in [docs/reports/GAP_REGISTER.md](../reports/GAP_REGISTER.md) (`187` open/non-live items: `103` launch-blocking, `84` non-blocking). This ledger summarizes architectural gaps mapped to build-pack Steps 0–20.

| Gap ID | Severity | Domain | Description | Repo Evidence | Target Step |
|---|---|---|---|---|---|
| `GAP-001` | High | Governance | `GEMINI.md` previously instructed direct push to `main` (fixed in PR #75) | `GEMINI.md:10-28` | Step 0 (PR #75) |
| `GAP-002` | High | Staging | Synchronous PG startup migrations had no timeouts/release opt-out (bounded + opt-out added in PR #76); live Render staging probe unverified | `api_server.py:12572-12599`, `migrations/pg_runner.py`, `render.yaml` | Step 0 (PR #76) + Paid Host |
| `GAP-003` | High | Hosting | Render free web service sleeps after 15 idle minutes; incompatible with 24x7 operation | `render.yaml:16` | Before Step 4 |
| `GAP-004` | High | Architecture | `api_server.py` is a `12,751`-line monolith | `api_server.py` | Step 1 |
| `GAP-005` | High | Duplication | 9+ agent factory files, 4 vault modules, 4 legacy model gateway/router files, multiple approval files | `core/*factory*`, `core/*vault*`, `core/model_gateway*.py` | Step 1 |
| `GAP-006` | Critical | Runtime | LangGraph, Google ADK, and Temporal adapters are import probes running local simulations (`SANDBOX`, `live: False`) | `core/langgraph/adapter.py:59-79`, `core/adk/adapter.py:52-79`, `core/temporal/adapter.py:54-82` | Step 4 & Step 8 |
| `GAP-007` | High | Connectors | All 7 wave-1 connectors return `{}` in live mode instead of real API calls or `NOT_IMPLEMENTED` | `core/connectors/wave1/*.py:19` | Step 13 |
| `GAP-008` | High | Security | 4 GitHub Dependabot alerts on `main` (1 critical, 2 high, 1 moderate) reported during push | GitHub push banner | Step 3 |
| `GAP-009` | High | Governance | 50 of 88 `fix-*.md` requests lack external OpenCode review digest and human owner signature | `security/fix_requests/TRACKER.md` | Ongoing (Owner/OpenCode) |
| `GAP-010` | Medium | Live Proof | No live LLM provider keys, live PG16 URL, or real connector sandbox credentials verified locally | `core/llm_runtime.py`, `tests/test_staging_readiness_auth_and_migrations.py` | Steps 4, 5, 13, 20 |
| `GAP-011` | Medium | Verification | No CI import-boundary check enforcing `core/ports/` contracts or outbound side-effect gate | `.github/workflows/` | Steps 1 & 2 |
| `GAP-012` | Medium | Industry | Industry/compliance packs need T0–T4 truthfulness gating and hospitality/healthcare T3 verification | `packs/industries/` | Step 16 |
| `GAP-013` | Medium | Hybrid | Disconnect/safe-state drill not yet executed across separated control/data/execution planes | `deploy/`, `k8s/`, `core/edge/`, `core/residency/` | Step 17 |
