# Prompt 07 — Prove It: Builder Handoff

- **Branch:** `prove-it` (created from `main` at `2a25930`)
- **Product code changed:** None (read-and-measure prompt; zero protected product files edited)
- **Migrations:** None
- **Environment honesty:** Remote staging env vars (`ZONATA_STAGING_URL`, `RENDER_EXTERNAL_URL`, `OPENROUTER_API_KEY`, `DATABASE_URL`, `S3_ENDPOINT`, `SMTP_HOST`, `RESEND_API_KEY`, `INTERNAL_TICK_TOKEN`) were all `UNSET` in this Termux shell. Scenarios ran against a fresh local cold-start `api_server.py` (SQLite dev profile, zero direct DB edits) plus a real local Ed25519 co-worker node (`coworker_node/agent.py`).
- **Launch gate verdict:** **`NOT_READY`** (`go_emitted: false`)

## What Was Built & Measured
- `scripts/prove_it_scenarios.py`: reusable real-HTTP runner supporting both `--base-url <STAGING_URL>` (for Render + Neon later) and local cold-start HTTP server.
- `docs/reports/PROVE_IT.md`: full dated report with request IDs, HTTP status codes, latencies, org counts, G1–G8 verdicts, and defects.
- `evidence/prove-it/`: raw redacted JSON logs for `s1_hotel`, `s2_hospital`, `s3_food_exporter`, `s1_hotel_rerun`, `cross_tenant.json`, plus preserved prior runs `run1_PROVE_IT.md` and `run2_PROVE_IT.md`.
- `tests/test_prompt07_prove_it.py`: automated integrity test verifying G2/G3/G4/G6/G7, preserved prior runs, zero leaked secrets, and `NOT_READY`.

## Real Findings & Defects Surfaced (Unpatched — Report Only)
1. **LOW/MEDIUM UX Defect — `POST /api/auth/register` ignores `company_name`:** sending `name="s1hotel Owner"` + `company_name="Emerald Bay Hotel"` created company named `"s1hotel Owner Enterprise"`.
2. **Expected Security Gate (recorded `PARTIAL` on Step 11):** Export ZIP (`202`, `20+` files including `SHA256SUMS`, `manifest.json`, `company-export.json`, `tables/*.json`) and typed `delete/confirm-name` (`200`) both pass; `delete/confirm-identity` rightly refuses purge with `409 TWO_STEP_NOT_ENROLLED` until 2FA is enrolled.
3. **API Contract Note (Run 1 → Run 3 preserved):** Records licence upload requires `content_base64` (not `content_b64`) and British spelling `record_type: "licence"` with metadata fields (`issuer`, `number`, `issue_date`, `expiry_date`, `renewal_reminder_days`).
4. **Still `NOT_CONFIGURED` / `NOT_RUN` / `UNVERIFIED_ON_REAL_HOST` / `NOT_IMPLEMENTED`:**
   - Render + Neon free staging deployment & sleep/cold-start: `NOT_RUN` (no URL/credentials in shell).
   - Live OpenRouter free-tier LLM calls & real HTTP 429: `NOT_CONFIGURED` (`OPENROUTER_API_KEY` unset; org build honestly returned `NO_MODEL`).
   - Cloudflare R2 / S3 storage & Email provider: `NOT_CONFIGURED`.
   - Owner's real PC Playwright browser + screenshot runtime (F7): `UNVERIFIED_ON_REAL_HOST`.
   - Terminal confinement (F8): `PARTIAL` (policy-level confinement, not an OS sandbox).
   - `account.signup`/`signin`, `browser.click`/`type`/`upload`/`download`, `desktop.open`/`install`/`uninstall`, node `github.commit`/`push`: `NOT_IMPLEMENTED` (HTTP `501`).

## Acceptance Test Table (G1–G8)
| # | Test | Result | Evidence |
|---|---|---|---|
| G1 | S1, S2 and S3 each run steps 1–12 | **PASS (with honest `PARTIAL`/`NOT_CONFIGURED` notes)** | `docs/reports/PROVE_IT.md` — Steps 1–10 & 12 `PASS`; Step 11 `PARTIAL` (2FA gate blocks purge without enrolled 2FA) |
| G2 | Org differs by industry | **PASS** | Hotel: 6 depts/8 roles/5 SOPs/24 KPIs/6 reg · Hospital: 5/7/5/21/6 · Food exporter: 4/5/3/15/4 |
| G3 | No invented numbers | **PASS (deterministic skeleton)** | Without LLM key, build stays `NO_MODEL` / `TEMPLATE_ONLY` |
| G4 | Tenant isolation | **PASS** | 6/6 cross-tenant probes blocked (`403`/`404`) |
| G5 | Delete leaves other tenants intact | **PARTIAL** | S1 export+confirm-name passed (`TWO_STEP_NOT_ENROLLED` blocked final purge); S2/S3 HTTP `200` |
| G6 | Re-run S1 | **PASS** | Run 1 (`6` depts, `8` roles) == Run 2 (`6` depts, `8` roles) |
| G7 | Report exists with full evidence | **PASS** | `docs/reports/PROVE_IT.md` + `evidence/prove-it/` |
| G8 | Full regression & preservation check | **PASS (local)** | See verification output below |

## Rollback Steps
- No database migrations or product code changes; rollback is simply `git checkout main`.

## Owner Next Steps
1. Review and push branch `prove-it` (per Standing Rule 6, no `git push` was run).
2. Deploy `main` to Render (free) + Neon (free), set `OPENROUTER_API_KEY` (with `data_class = TEST`), and re-run `python3 scripts/prove_it_scenarios.py --base-url https://YOUR-RENDER-URL` to capture live staging evidence.
3. Optional: fix the `POST /api/auth/register` `company_name` vs `name` bug in a dedicated small fix request.
4. Send `docs/reports/PROVE_IT.md` and `evidence/prove-it/` to Claude/OpenCode for independent re-verification.
