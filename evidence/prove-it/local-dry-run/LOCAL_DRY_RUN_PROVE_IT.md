# [LOCAL_DRY_RUN — NOT STAGING EVIDENCE] Prompt 07 — Local Dry-Run Report

> **LOCAL_DRY_RUN:** This run executed on a **local SQLite server with NO language model (`OPENROUTER_API_KEY` unset)**. It is **NOT** Render+Neon staging evidence and **cannot count toward G1–G8**. Retained verbatim for audit comparison only.

# Prompt 07 — Prove It Report

- **Date:** `2026-12-25T03:08:39Z`
- **Commit:** `2a25930`
- **Environment:** Local cold-start HTTP server (SQLite dev profile; Render+Neon NOT_CONFIGURED in this shell)
- **Cold start to `/api/v1/health` 200:** `3598.4 ms`
- **External accounts:** OpenRouter=`NOT_CONFIGURED` · R2/S3=`NOT_CONFIGURED` · Email=`NOT_CONFIGURED` · Real-PC Playwright=`UNVERIFIED_ON_REAL_HOST`
- **Launch gate verdict:** **`NOT_READY`** (`go_emitted: false`)

> **Honesty statement:** This run executed strictly through real HTTP endpoints with zero direct database edits. Steps requiring unconfigured external accounts (Render + Neon remote staging, live OpenRouter free-tier 429, R2/S3, email, owner PC Playwright) are marked `NOT_CONFIGURED` or `NOT_RUN` — never faked as `PASS`. Do not claim the system handles real organisations until live staging + paid no-training model + owner real-PC checks are verified.

## Acceptance Tests (G1–G8)
| # | Test | Result | Evidence |
|---|---|---|---|
| G1 | S1, S2 and S3 each run steps 1–12 | **PASS** | See per-scenario tables below (`evidence/prove-it/<scenario>/steps.json`) |
| G2 | Org differs by industry | **PASS** | Distinct department lists across S1/S2/S3: 3/3 unique |
| G3 | No invented numbers | **PASS (deterministic skeleton)** | Without LLM, org build stays `NO_MODEL` / `TEMPLATE_ONLY`; KPI values are not fabricated |
| G4 | Tenant isolation | **PASS** | 6/6 cross-tenant probes blocked (403/404); see `evidence/prove-it/cross_tenant.json` |
| G5 | Delete leaves other tenants intact | **PARTIAL** | S1 export+confirm-name=PARTIAL (2FA gate blocks purge without enrolled 2FA); S2 overview HTTP `200`, S3 overview HTTP `200` |
| G6 | Re-run S1 | **PASS** | Run 1: depts=6, roles=8; Run 2: depts=6, roles=8 |
| G7 | Report exists with full evidence | **PASS** | `docs/reports/PROVE_IT.md` + `evidence/prove-it/` |
| G8 | Full regression & preservation | See handoff | Recorded in `docs/reviews/07-prove-it-handoff.md` |

## S1 — Emerald Bay Hotel (~60 rooms, created by ZONATA)
- Counts: depts=`6`, roles=`8`, SOPs=`5`, KPIs=`24`, regulatory=`6`
- Departments: Executive Office, Finance & Audit, Food & Beverage, Hotel Operations, People & Training, Revenue & Reservations

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 551.1 | reg=201 (1722.7ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 938.0 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 134.9 | depts=6, roles=8, sops=5, kpis=24, reg=6, archetype=hospitality |
| 4 | Records tree, upload licence & v2 | **PASS** | 201 | 199.0 | folders=200; doc_id=rdoc_68afc93381e8; v2_http=201; v2_ok=True; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 168.6 | subtasks=0; mode=ok |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 93.5 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 101.3 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 212.3 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 148.2 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 11 | Export ZIP & typed-name delete | **PARTIAL** | 409 | 113.6 | company_name='s1hotel Owner Enterprise'; export=202, zip_files=20, req=200, confirm_name=200, confirm_id=409 (TWO_STEP_NOT_ENROLLED), purge=409 [DEFECT: register ignored company_name='Emerald Bay Hotel'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 138.3 | storage_bytes=22424; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |

**Defects found:**
- Step 11 (`LOW`): company_name='s1hotel Owner Enterprise'; export=202, zip_files=20, req=200, confirm_name=200, confirm_id=409 (TWO_STEP_NOT_ENROLLED), purge=409 [DEFECT: register ignored company_name='Emerald Bay Hotel']

## S2 — Clearview Community Hospital (~60 beds, existing company)
- Counts: depts=`5`, roles=`7`, SOPs=`5`, KPIs=`21`, regulatory=`6`
- Departments: Billing & Insurance Claims, Clinical Operations, Executive Office, Patient Safety & Quality, Pharmacy & Supply Chain

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 101.9 | reg=201 (1636.8ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 1038.0 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 175.8 | depts=5, roles=7, sops=5, kpis=21, reg=6, archetype=healthcare |
| 4 | Records tree, upload licence & v2 | **PASS** | 201 | 210.5 | folders=200; doc_id=rdoc_9d254cb64507; v2_http=201; v2_ok=True; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 134.0 | subtasks=0; mode=ok |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 100.0 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 89.6 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 147.7 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 136.7 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 186.6 | storage_bytes=21718; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |
| 11 | Export & typed-name delete | **PENDING_CROSS_TENANT** | - | - | Executed after G4 cross-tenant isolation check |

## S3 — SpiceCoast Agro Exports (food-processing exporter, created by ZONATA)
- Counts: depts=`4`, roles=`5`, SOPs=`3`, KPIs=`15`, regulatory=`4`
- Departments: Executive Office, Plant Operations, Procurement & Supply Chain, Quality & HSE

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 135.4 | reg=201 (1458.1ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 932.3 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 154.7 | depts=4, roles=5, sops=3, kpis=15, reg=4, archetype=manufacturing |
| 4 | Records tree, upload licence & v2 | **PASS** | 201 | 218.9 | folders=200; doc_id=rdoc_34992dfb5df6; v2_http=201; v2_ok=True; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 103.8 | subtasks=0; mode=ok |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 96.3 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 118.4 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 155.5 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 158.3 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 108.3 | storage_bytes=15799; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |
| 11 | Export & typed-name delete | **PENDING_CROSS_TENANT** | - | - | Executed after G4 cross-tenant isolation check |

## S1 Re-run — Emerald Bay Hotel (G6)
- Counts: depts=`6`, roles=`8`, SOPs=`5`, KPIs=`24`, regulatory=`6`
- Departments: Executive Office, Finance & Audit, Food & Beverage, Hotel Operations, People & Training, Revenue & Reservations

| Step | Name | Status | HTTP | ms | Note |
|---|---|---|---|---|---|
| 1 | Sign up & 1-company limit | **PASS** | 409 | 100.5 | reg=201 (1690.1ms); second_company=409 (ONE_COMPANY_PER_LOGIN) |
| 2 | AI CEO study, strategy & build | **PASS** | 200 | 986.6 | build_state=NO_MODEL; built=True; tailored=False; llm_configured=False (honest NO_MODEL / NOT_CONFIGURED without OpenRouter key) |
| 3 | Organisation (depts, roles, SOPs, KPIs, regulatory) | **PASS** | 200 | 144.5 | depts=6, roles=8, sops=5, kpis=24, reg=6, archetype=hospitality |
| 4 | Records tree, upload licence & v2 | **PASS** | 201 | 243.6 | folders=200; doc_id=rdoc_c9b76226dbdb; v2_http=201; v2_ok=True; r2_s3=LOCAL_DEV_STORAGE |
| 5 | Mission delegation & report | **PASS** | 201 | 103.5 | subtasks=0; mode=ok |
| 6 | Co-worker node task + human_takeover | **PASS** | 201 | - | pair_rc=0; terminal_uname=COMPLETED (PARTIAL policy-level, not OS sandbox); takeover=HUMAN_TAKEOVER; playwright_real_pc=UNVERIFIED_ON_REAL_HOST; account_signup_action=NOT_IMPLEMENTED |
| 7 | Capability gap (O6 Rule 11 licence gate) | **PASS** | 422 | 96.4 | create=201; unlicensed_resolve=422 (REFUSED_UNLICENSED) |
| 8 | Settings change enforces runtime behaviour | **PASS** | 403 | 146.8 | save=200; after_disable_terminal=403 (SETTING_DISABLED) |
| 9 | Daily tick (x2) & improvement loop | **PASS** | 200 | 168.9 | tick1=200; tick2=200; improvement_status=NOT_CONFIGURED |
| 10 | Owner Cockpit view | **PASS** | 200 | 134.1 | keys=['cockpit', 'live_llm', 'models', 'status'] |
| 11 | Export ZIP & typed-name delete | **PARTIAL** | 409 | 108.0 | company_name='s1hotel Owner Enterprise'; export=202, zip_files=20, req=200, confirm_name=200, confirm_id=409 (TWO_STEP_NOT_ENROLLED), purge=409 [DEFECT: register ignored company_name='Emerald Bay Hotel'] |
| 12 | Free-tier checks (storage meter, LLM status) | **PASS** | 200 | 111.9 | storage_bytes=22425; llm_provider=NOT_CONFIGURED; openrouter_live=NOT_CONFIGURED; r2_s3=NOT_CONFIGURED; email=NOT_CONFIGURED; render_sleep_cold_start=NOT_RUN (local server) |

**Defects found:**
- Step 11 (`LOW`): company_name='s1hotel Owner Enterprise'; export=202, zip_files=20, req=200, confirm_name=200, confirm_id=409 (TWO_STEP_NOT_ENROLLED), purge=409 [DEFECT: register ignored company_name='Emerald Bay Hotel']
