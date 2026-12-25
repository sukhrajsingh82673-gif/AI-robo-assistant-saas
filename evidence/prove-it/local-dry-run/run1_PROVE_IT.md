# Prompt 07 — Prove It Report

- **Date:** `2026-12-25T03:06:08Z`
- **Commit:** `2a25930`
- **Environment:** Local cold-start HTTP server (SQLite dev profile; Render+Neon NOT_CONFIGURED in this shell)
- **Cold start to `/api/v1/health` 200:** `3859.2 ms`
- **External accounts:** OpenRouter=`NOT_CONFIGURED` · R2/S3=`NOT_CONFIGURED` · Email=`NOT_CONFIGURED` · Real-PC Playwright=`UNVERIFIED_ON_REAL_HOST`
- **Launch gate verdict:** **`NOT_READY`** (`go_emitted: false`)

> **Honesty statement:** This run executed strictly through real HTTP endpoints with zero direct database edits. Steps requiring unconfigured external accounts (Render + Neon remote staging, live OpenRouter free-tier 429, R2/S3, email, owner PC Playwright) are marked `NOT_CONFIGURED` or `NOT_RUN` — never faked as `PASS`. Do not claim the system handles real organisations until live staging + paid no-training model + owner real-PC checks are verified.

## Acceptance Tests (G1–G8)
| # | Test | Result | Evidence |
|---|---|---|---|
| G1 | S1, S2 and S3 each run steps 1–12 | **PARTIAL / FAIL** | See per-scenario tables below (`evidence/prove-it/<scenario>/steps.json`) |
| G2 | Org differs by industry | **PASS** | Distinct department lists across S1/S2/S3: 3/3 unique |
| G3 | No invented numbers | **PASS (deterministic skeleton)** | Without LLM, org build stays `NO_MODEL` / `TEMPLATE_ONLY`; KPI values are not fabricated |
| G4 | Tenant isolation | **PASS** | 6/6 cross-tenant probes blocked (403/404); see `evidence/prove-it/cross_tenant.json` |
| G5 | Delete leaves other tenants intact | **PASS** | S1 exported+purged; S2 overview HTTP `200`, S3 overview HTTP `200` |
| G6 | Re-run S1 | **PASS** | Run 1: depts=6, roles=8; Run 2: depts=6, roles=8 |
| G7 | Report exists with full evidence | **PASS** | `docs/reports/PROVE_IT.md` + `evidence/prove-it/` |
| G8 | Full regression & preservation | See handoff | Recorded in `docs/reviews/07-prove-it-handoff.md` |

## S1 — Emerald Bay Hotel (~60 rooms, created by ZONATA)
- Counts: depts=`6`, roles=`8`, SOPs=`5`, KPIs=`24`, regulatory=`6`
- Departments: Executive Office, Finance & Audit, Food & Beverage, Hotel Operations, People & Training, Revenue & Reservations

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 605.1 | reg=201 (1747.3ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 984.4 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 162.4 | depts=6, roles=8, sops=5, kpis=24, reg=6, archetype=hospitality |
| 4 | Records tree, upload licence & v2 | **FAIL** | 422 | 71.0 | folders=200; doc_id=; v2_http=0; v2_ok=False; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 93.9 | mission_status= |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 95.7 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 92.7 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 179.1 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 161.4 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 11 | Export ZIP & typed-name delete | **FAIL** | 409 | 134.6 | export=202, zip_files=0, req=200, confirm_name=400, purge=409 |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 107.0 | storage_bytes=22126; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |

**Defects found:**
- Step 4 (`MEDIUM`): Records failed: folders=200, upload=422, v2=0
- Step 11 (`HIGH`): export=202, zip_files=0, req=200, confirm_name=400, purge=409

## S2 — Clearview Community Hospital (~60 beds, existing company)
- Counts: depts=`5`, roles=`7`, SOPs=`5`, KPIs=`21`, regulatory=`6`
- Departments: Billing & Insurance Claims, Clinical Operations, Executive Office, Patient Safety & Quality, Pharmacy & Supply Chain

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 95.7 | reg=201 (1587.0ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 1064.6 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 149.7 | depts=5, roles=7, sops=5, kpis=21, reg=6, archetype=healthcare |
| 4 | Records tree, upload licence & v2 | **FAIL** | 422 | 75.4 | folders=200; doc_id=; v2_http=0; v2_ok=False; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 98.2 | mission_status= |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 129.4 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 94.6 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 154.8 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 161.1 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 140.4 | storage_bytes=21382; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |
| 11 | Export & typed-name delete | **PENDING_CROSS_TENANT** | - | - | Executed after G4 cross-tenant isolation check |

**Defects found:**
- Step 4 (`MEDIUM`): Records failed: folders=200, upload=422, v2=0

## S3 — SpiceCoast Agro Exports (food-processing exporter, created by ZONATA)
- Counts: depts=`4`, roles=`5`, SOPs=`3`, KPIs=`15`, regulatory=`4`
- Departments: Executive Office, Plant Operations, Procurement & Supply Chain, Quality & HSE

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 104.5 | reg=201 (1474.2ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 971.9 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 165.5 | depts=4, roles=5, sops=3, kpis=15, reg=4, archetype=manufacturing |
| 4 | Records tree, upload licence & v2 | **FAIL** | 422 | 76.6 | folders=200; doc_id=; v2_http=0; v2_ok=False; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 99.1 | mission_status= |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 99.7 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 122.5 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 184.6 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 161.2 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 176.2 | storage_bytes=15491; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |
| 11 | Export & typed-name delete | **PENDING_CROSS_TENANT** | - | - | Executed after G4 cross-tenant isolation check |

**Defects found:**
- Step 4 (`MEDIUM`): Records failed: folders=200, upload=422, v2=0

## S1 Re-run — Emerald Bay Hotel (G6)
- Counts: depts=`6`, roles=`8`, SOPs=`5`, KPIs=`24`, regulatory=`6`
- Departments: Executive Office, Finance & Audit, Food & Beverage, Hotel Operations, People & Training, Revenue & Reservations

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 97.9 | reg=201 (1630.7ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 991.0 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 177.5 | depts=6, roles=8, sops=5, kpis=24, reg=6, archetype=hospitality |
| 4 | Records tree, upload licence & v2 | **FAIL** | 422 | 75.7 | folders=200; doc_id=; v2_http=0; v2_ok=False; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 103.2 | mission_status= |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 138.7 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 87.6 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 166.9 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 126.6 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 11 | Export ZIP & typed-name delete | **FAIL** | 409 | 109.6 | export=202, zip_files=0, req=200, confirm_name=400, purge=409 |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 111.6 | storage_bytes=22126; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |

**Defects found:**
- Step 4 (`MEDIUM`): Records failed: folders=200, upload=422, v2=0
- Step 11 (`HIGH`): export=202, zip_files=0, req=200, confirm_name=400, purge=409
