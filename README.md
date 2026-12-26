# ZONATA — Autonomous AI Company Operating System

[![CI](https://github.com/sukhrajsingh82673-gif/AI-robo-assistant-saas/actions/workflows/ci.yml/badge.svg)](https://github.com/sukhrajsingh82673-gif/AI-robo-assistant-saas/actions/workflows/ci.yml)
[![CodeQL](https://github.com/sukhrajsingh82673-gif/AI-robo-assistant-saas/actions/workflows/codeql.yml/badge.svg)](https://github.com/sukhrajsingh82673-gif/AI-robo-assistant-saas/actions/workflows/codeql.yml)
[![Security Policy](https://img.shields.io/badge/security-policy-blue)](SECURITY.md)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Node](https://img.shields.io/badge/node-20%2B-green)
![OpenAPI](https://img.shields.io/badge/OpenAPI-3.1.0-brightgreen)
![Status](https://img.shields.io/badge/status-beta%20%7C%20NOT__READY-orange)

**ZONATA** is a multi-tenant AI company operating system (codename URA / RoboAssistant). Define a company and ZONATA scaffolds an executive hierarchy (AI CEO, departments, roles, SOPs, KRAs/KPIs, and workflows), routes model calls through a single LLM gateway with data-class controls, pairs an optional owner-controlled co-worker computer node, and records governed actions in an append-only evidence ledger.

> **Status:** Beta — launch gate **`NOT_READY`** (`go_emitted: false`, 104 open blockers in [`docs/reports/STEP11_P7_LAUNCH_GATE.json`](docs/reports/STEP11_P7_LAUNCH_GATE.json)).
> As recorded in [`docs/reports/PROVE_IT.md`](docs/reports/PROVE_IT.md), the Render staging deployment (`https://zonata-staging.onrender.com`) was last observed serving `fa6ffcb` on branch `ui-redesign`, behind `main`; live staging scenario runs (S1–S3) are `NOT_RUN` until staging is redeployed from `main`.

> **Honesty Contract:** Status labels in this repository distinguish verified behavior from gaps:
> `LIVE_VERIFIED`, `PARTIAL`, `SANDBOX`, `NOT_CONFIGURED`, `NOT_IMPLEMENTED`, `UNVERIFIED_ON_REAL_HOST`, `BROKEN`, and `LOCAL_DRY_RUN`.
> Missing external credentials (LLM keys, SMTP/Resend, S3, ClamAV, billing providers) report `NOT_CONFIGURED`; unbuilt paths report `NOT_IMPLEMENTED`.

---

## Architecture Overview

```
Human Owner (approvals, kill switches, reserved decisions)
        │
        ▼
Edge Gateway & Auth (api_server.py, session/CSRF, rate limits, tenant scoping)
        │
        ├── Settings Control Centre (single registry, scope caps, presets, enforcement report)
        ├── LLM Gateway (OpenRouter / configurable providers, data_class TEST vs REAL firewall)
        ├── AI CEO & Organisation Builder (departments, roles, SOPs, KRAs/KPIs, workflows)
        ├── Records Workspace (company-scoped folder tree, exports, deletion workflow)
        └── Co-worker Node Protocol (Ed25519-signed tasks, URL policy, terminal flag allow-list)
        │
        ▼
Governance & Backbone (Constitution, PolicyEngine, Action Gateway, Approvals, Evidence Ledger, Kill Switch)
        │
        ▼
Storage (SQLite for local dev/CI unit mode · PostgreSQL 16 with RLS in CI qualification & staging)
```

---

## Verification & Environment Boundaries

| Surface | Local Dev (SQLite) | GitHub Actions CI | Notes |
| :--- | :--- | :--- | :--- |
| **Core & Feature Suites** | Runs in isolated SQLite mode (`307` `tests/test_*.py` files) | Verified on `main` (PR #68 full suite: `3113 passed, 35 skipped`) | Always run with `ZONATA_DB_DIALECT=sqlite ZONATA_TEST_MODE=1` |
| **PostgreSQL 16 + Forced RLS** | Requires local Postgres 16 / Docker | Verified in CI (PR #68 PG16 jobs: `8/8` + `17/17`, 0 skipped) | Tests migrations, RLS policies, and cross-tenant isolation |
| **Co-worker Browser Runtime** | `UNVERIFIED_ON_REAL_HOST` on Termux (no Playwright) | Server/policy tests run; browser runtime unverified on live host | Terminal confinement is policy-level (`PARTIAL`), not an OS sandbox |
| **External Providers (LLM, S3, SMTP, ClamAV, Billing)** | `NOT_CONFIGURED` unless env vars are set | Sandbox / mocked fixtures | Credentials supplied only by the deployment owner |
| **Staging End-to-End (S1–S3)** | `LOCAL_DRY_RUN` archived under `evidence/prove-it/local-dry-run/` | `NOT_RUN` on staging | Blocked until staging deploys `main` |

---

## Setup & Commands

Requirements: **Python 3.12** (CI and `Dockerfile` target; Python 3.13 and later are not supported until the dependency pins change, because `numpy` then builds from source), `pip`, and **Node.js 20+** (frontend syntax checks and JSDOM UI tests).

### 1. Local Setup

```bash
git clone https://github.com/sukhrajsingh82673-gif/AI-robo-assistant-saas.git
cd AI-robo-assistant-saas

python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm ci
```

Start the API and web UI locally on `http://localhost:8080`:

```bash
python3 api_server.py 8080
curl -s http://127.0.0.1:8080/health
```

For an isolated disposable SQLite database (already gitignored via `storage/runtime*.db` in `.gitignore`):

```bash
ZONATA_DB_PATH=storage/runtime-dev.db APP_ENV=development python3 api_server.py 8101
curl -s http://127.0.0.1:8101/health
```

### 2. Test & Verification Commands

> **Note:** The full pytest suite takes about **55 minutes in CI**, so run targeted tests locally.

```bash
# Targeted preservation & fix-lane checks
python3 -m pytest -q tests/test_preservation_step10.py tests/test_step10b_fix_lane.py

# UI smoke & frontend/bytecode build checks
npm run build
npm run test:ui

# Generated report freshness check
python3 scripts/check_generated_reports_fresh.py

# AST security linters
python3 scripts/anti_evasion_linter.py
python3 scripts/anti_bypass_linter.py

# Full pytest suite (isolated SQLite mode; ~55 min in CI — prefer targeted tests locally)
env -u DATABASE_URL -u DATABASE_URL_UNPOOLED ZONATA_DB_DIALECT=sqlite ZONATA_TEST_MODE=1 python3 -m pytest -q
```

---

## Environment Variables

Variable names and purposes only — **never** commit or paste values. Full templates live in `render.yaml`, `.env.production.example`, and `production.env.example`. Environment classification (`APP_ENV` and `ZONATA_ENV`) is handled by [`core/runtime_env.py`](core/runtime_env.py) and fails closed: anything not explicitly dev/test is treated as non-dev.

| Variable | Purpose |
| :--- | :--- |
| `APP_ENV` | Runtime mode (`development`, `test`, `staging`, `production`); non-dev enforces strict checks |
| `ZONATA_ENV` | Secondary runtime mode checked alongside `APP_ENV` (conflicts fail closed) |
| `PORT` | HTTP port bound by `api_server.py` |
| `DATABASE_URL` | PostgreSQL 16 connection string (empty/unset for local SQLite mode) |
| `ZONATA_DB_DIALECT` | Database dialect override (`sqlite` or `postgres`) |
| `ZONATA_DB_PATH` | SQLite database file path for local development or tests |
| `ZONATA_TEST_MODE` | Enables isolated test-mode fixtures (`1` only in dev/CI tests) |
| `DATABASE_MIN_POOL_SIZE` / `DATABASE_MAX_POOL_SIZE` | PostgreSQL connection pool bounds (`render.yaml`) |
| `ZONATA_AUTH_SECRET` | Primary signing secret for auth sessions/tokens |
| `JWT_SECRET` / `SESSION_SECRET` | JWT and session signing secrets (configured on staging/production) |
| `METRICS_AUTH_TOKEN` | Bearer token protecting metrics endpoint when `ZONATA_PROTECT_METRICS` is enabled |
| `ZONATA_SETTINGS_MASTER_KEY` | Master encryption key for `SettingsSecretVault` (fails closed without it in non-dev) |
| `KMS_MASTER_KEY` | Master key reference for KMS-backed envelope encryption |
| `SECRET_VAULT_KEY` | Master key for `core/secret_vault.py` |
| `BENCHMARK_VAULT_KEY` | Master key for `core/benchmarks/vault.py` (fails closed without it in non-dev) |
| `ZONATA_ALLOW_DEV_VAULT_KEY` | Explicit dev-only opt-in (`1`) to permit ephemeral dev vault keys; ignored in staging/production |
| `OPENROUTER_API_KEY` | API key for OpenRouter LLM gateway calls (free/TEST tiers require `data_class = TEST`) |
| `INTERNAL_TICK_TOKEN` | Shared token authenticating internal scheduled tick requests |
| `ALERT_WEBHOOK_TOKEN` | Shared secret token authenticating inbound Alertmanager webhooks (`POST /api/telemetry/alerts/webhook`; fails closed if unset) |
| `MAX_DESIGN_PARTNER_ORGS` | Maximum active organisations allowed under restricted pilot mode (default `3`) |
| `ZONATA_STRICT_AUTH` | Forces strict auth enforcement and non-dev behavior when set to `1` |
| `ZONATA_DISABLE_DEMO_SEED` | Disables seeding of demo records at startup |
| `ZONATA_CLEAN_STARTUP` | Template/deploy config flag for clean startup (currently not read in Python code) |
| `ZONATA_ALLOW_HOST_SHELL` | Controls whether host shell execution is allowed (`0` in staging/production) |
| `ZONATA_EMBEDDED_WORKER` | Enables or disables the embedded background worker loop |
| `ZONATA_PROTECT_METRICS` | Requires `METRICS_AUTH_TOKEN` on metrics endpoints |
| `S3_ENDPOINT` / `S3_BUCKET` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` | Object storage configuration for evidence and backups (Compose maps `S3_SECRET_KEY` to `AWS_SECRET_ACCESS_KEY`; Python reads `S3_SECRET_ACCESS_KEY`) |
| `SMTP_HOST` / `RESEND_API_KEY` | Outbound email provider settings (`NOT_CONFIGURED` if absent) |
| `CLAMAV_HOST` / `CLAMAV_PORT` | ClamAV daemon host and port for antivirus scanning |

---

## Repository Layout

| Path | Description |
| :--- | :--- |
| `api_server.py`, `cli.py` | Unified HTTP API server and CLI |
| `core/` | Domain engine: auth, governance, settings control centre, LLM gateway, org builder, co-worker policy, runtime env, records, billing, compliance |
| `coworker_node/` | Owner-side co-worker computer daemon (Ed25519 identity, policy enforcement) |
| `web/` | Web shell, workspace views, design tokens (`web/ura_ui.css`), icon set (`web/icons.js`), PWA |
| `migrations/` | Additive PostgreSQL 16 schemas, RLS policies, and rollback SQL |
| `packs/`, `evals/` | Declarative industry packs and golden evaluations |
| `scripts/` | Linters, preservation/fix-lane checkers, baseline resealing, scenario runners |
| `security/` | Protected-path policies (`protected_paths*.yaml`), incident records, and unsigned/signed fix requests (`fix_requests/`) |
| `docs/` | Specs, ADRs, baselines, reports, and Prompt 01–07 handoffs/reviews — see [`docs/README.md`](docs/README.md) |
| `evidence/` | Archived dry-run and qualification evidence (e.g. `evidence/prove-it/local-dry-run/`) |
| `tests/` | Unit, integration, preservation, PG16 RLS, UI, and adversarial tests (`307` `test_*.py` files) |

> **Preservation note:** Several older root-level files (such as `hello.ts`, `neon.ts`, `openapi_v4.json`–`v8.json`, `anti-gravity-instructions.md`, `serve_web.py`, and `run_production_reality_demonstrations.py`) are recorded in `docs/baselines/STEP1-5_BASELINE.json`–`STEP1-9_BASELINE.json` and are intentionally retained so cryptographic preservation checks remain valid.

---

## Documentation, Governance & Security

- **Documentation index:** [`docs/README.md`](docs/README.md)
- **Changelog (PRs #51–#69):** [`CHANGELOG.md`](CHANGELOG.md)
- **Contributing & roles:** [`CONTRIBUTING.md`](CONTRIBUTING.md)
- **Security policy & vulnerability reporting:** [`SECURITY.md`](SECURITY.md)
- **Gap register:** [`docs/reports/GAP_REGISTER.md`](docs/reports/GAP_REGISTER.md)
- **Launch gate artifact:** [`docs/reports/STEP11_P7_LAUNCH_GATE.json`](docs/reports/STEP11_P7_LAUNCH_GATE.json)
- **Third-party licences:** [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)
- **Licence decision record:** [`docs/OWNER_DECISION_LICENSE.md`](docs/OWNER_DECISION_LICENSE.md)

## Licence

Licence: owner decision pending

No `LICENSE` file is currently present in this repository; default copyright applies until the repository owner selects a licence (see [`docs/OWNER_DECISION_LICENSE.md`](docs/OWNER_DECISION_LICENSE.md)). Third-party dependency licences are tracked in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
