# Prompt 07 (Take 2) — Live Staging Preflight Report

- **Date:** `2026-12-25T03:24:00Z`
- **Target staging URL:** `https://zonata-staging.onrender.com`
- **Local branch / expected commit:** `prove-it` (branched from `main` @ `2a25930`)
- **Launch gate verdict:** **`NOT_READY`** (`go_emitted: false`)
- **Prior local dry-run:** Archived (not deleted) at `evidence/prove-it/local-dry-run/LOCAL_DRY_RUN_PROVE_IT.md` — labeled **`LOCAL_DRY_RUN`**, **does NOT count toward G1–G8**.

## Preflight Results (STOPPED per Item 2)
| # | Preflight Check | Result | Evidence |
|---|---|---|---|
| P1 | `/healthz` HTTP 200 | **PASS** | `HTTP/2 200`, `x-request-id: req_8fa87d81a6`, PostgreSQL `CONNECTED`, `uptime_seconds: 12.72` (cold start ~26s) |
| P2 | `/readyz` HTTP 200 | **PASS** | `HTTP/2 200`, `database_dialect: "postgresql"`, `merkle_ledger: "INTEGRITY_VERIFIED"`, `cryptography_version: "50.0.2"` |
| P3 | Deployed commit >= `2a25930` | **FAIL (BLOCKER)** | Serving **`commit: "fa6ffcbfb18d7ce441f077372c30fcee59c7b37d"`**, **`branch: "ui-redesign"`** — **318 commits behind `main` (`2a25930`)** |
| P4 | Migrations `0044`–`0049` applied | **NOT_RUN (blocked by P3)** | Staging is on `origin/ui-redesign` (`fa6ffcb`), predating Prompts 01–06 |
| P5 | OpenRouter "Test connection" on TEST tenant | **NOT_RUN (blocked by P3)** | Stopped before writing to outdated staging deployment |
| P6 | `INTERNAL_TICK_TOKEN` / `zonata-tick` workflow | **NOT_RUN (blocked by P3)** | Not triggered against outdated `fa6ffcb` |

## Scenario Status (G1–G8)
No local run was substituted. Because Preflight P3 **failed**, S1, S2, and S3 were **NOT_RUN** against staging.

| # | Test | Result | Reason |
|---|---|---|---|
| G1 | S1, S2 and S3 run steps 1–12 on staging | **NOT_RUN** | Blocked by Preflight P3 (staging at `fa6ffcb`, branch `ui-redesign`) |
| G2 | Org differs by industry | **NOT_RUN** | Requires real staging run with real model |
| G3 | No invented numbers (real model + sources) | **NOT_RUN** | Requires real staging run with OpenRouter key |
| G4 | Tenant isolation (staging PG16) | **NOT_RUN** | Blocked by Preflight P3 |
| G5 | Export + 2FA-enrolled delete leaves others intact | **NOT_RUN** | Blocked by Preflight P3 |
| G6 | Re-run S1 on staging | **NOT_RUN** | Blocked by Preflight P3 |
| G7 | Report exists with full evidence | **PASS** | `docs/reports/PROVE_IT.md` + archived `evidence/prove-it/local-dry-run/` |
| G8 | Full regression & preservation | See handoff | Local preservation + freshness + secret scan verified |

## Defect Logged
- **`auth:register_ignores_company_name` (Medium severity):** Discovered during the local dry-run — `POST /api/auth/register` with `name="s1hotel Owner"` + `company_name="Emerald Bay Hotel"` created company `"s1hotel Owner Enterprise"`. Logged in `core/readiness/gap_register.py` → `docs/reports/GAP_REGISTER.md`.

## Owner Action Required to Unblock Take 3
1. Switch the Render service `zonata-staging` to deploy **`main`** (`2a25930` or later, **not** `ui-redesign`).
2. Confirm migrations `0044`–`0049` ran on Neon PostgreSQL 16 and `OPENROUTER_API_KEY` is configured on Render (with `data_class = TEST`).
3. Note `pilot_envelope.max_organizations: 3` on staging (ensure room for S1/S2/S3 synthetic logins).
4. Trigger Take 3 against `https://zonata-staging.onrender.com` — run **S1 first** to preserve the 50/day free OpenRouter quota.
