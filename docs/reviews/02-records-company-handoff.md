# Prompt 02 Handoff — Records Folder System, One Login = One Company, Editable Company Profile

- **Branch:** `records-company` (created from `hotfix-ci-repair` at `8bf9c72`)
- **Rule 85 Fix Request:** `security/fix_requests/fix-052.md` (`owner_signature.signed: false` — awaiting owner review)
- **Migration:** `0045_step12_p2_records_company.sql` & `.down.sql` (`migrations/common/` and `migrations/pg/` with PG16 `ENABLE/FORCE ROW LEVEL SECURITY`)
- **Internal Reviewer Audit (`reviewer` subagent `2dbd5820`):** `Verdict: PASS` (static code & security audit across all modified files)

---

## 1. Summary of Changes

### R1 — Records Document-Style Folder System, Path Confinement, Storage & Auto-Filing
- **Unified Safe-Join (`core/path_safety.py`):**
  - `safe_tenant_join(base_dir, tenant_id, *parts)`, `validate_single_segment`, `validate_relative_key`, and `assert_safe_existing_file` enforce resolved containment inside `<base_dir>/<tenant_id>`, reject `..`, leading `/`, backslashes, Windows drive prefixes, null bytes, and reject any symlink before and after resolution.
  - Wired into `core/records_workspace.py`, `core/ports/storage.py` (`LocalStorageProvider`, `SeaweedFSS3Provider`, `SandboxStorageProvider`), `core/object_storage.py`, `core/enterprise_files.py`, `core/document_generator.py`, `core/company_setup/service.py`, `core/company_setup/export.py`, and `api_server.py` (`_draft_path` & `/api/assistant/documents/<id>/download`).
- **Folder Tree, Versions, Schemas & Quota (`core/records_workspace.py`, `core/records_tree.py`, `api_server.py`):**
  - Additive tables `record_folders`, `record_documents`, `record_versions` with unlimited folder depth, sibling name uniqueness for non-deleted folders, versioning, non-destructive version restore, search (title/type/extracted content text/metadata), soft-delete with `retention_until`, inline preview (`text`, `pdf`, `image`), binary download with SHA-256 verification, and storage quota/usage metrics.
  - Auto-provisions the 16 immutable (`kind='system'`) folders on company create/join (`Company profile`, `Legal and licences`, `Finance`, `HR and people`, `Operations`, `Sales and marketing`, `Technology`, `Compliance and risk`, `Strategy and board`, `SOP library`, `KRA and KPI`, `Training`, `Reports`, `Agents and employees`, `Evidence`, `Exports`). System folders reject rename/move/delete with `403 SYSTEM_FOLDER_IMMUTABLE`.
  - 12 validated record types in `RECORD_TYPE_SCHEMAS`: `document`, `file`, `licence`, `contract`, `policy`, `sop`, `report`, `minutes`, `decision`, `operation_record`, `evidence`, `data_record`.
  - Storage & Antivirus: `core/ports/storage.py` adds `LocalStorageProvider` (refusing staging/production without `ZONATA_ALLOW_LOCAL_STORAGE_DEV=1`) and AWS SigV4 support on `SeaweedFSS3Provider`; `resolve_storage_provider()` and `resolve_antivirus_provider()` fail closed to `NOT_CONFIGURED` on staging/production even when `ZONATA_TEST_MODE=1`. Uploads check size limits (`413 FILE_TOO_LARGE`) and EICAR/ClamAV verdict (`422 ANTIVIRUS_INFECTED`) before writing bytes.
  - RBAC on `/api/records/folders*`, `/api/records/documents*`, `/api/records/storage-usage`: mutating methods restricted to explicit write roles; `company_id` checked against tenant ownership.
- **Auto-Filing Hooks (`auto_file_record`):**
  - Missions (`core/work/service.py::create_mission`) -> `Operations` (`operation_record`, `created_by="agent"`)
  - Reports (`core/enterprise_reports.py::generate_report`) -> `Reports` (`report`, `created_by="agent"`)
  - SOPs (`core/sop/definition.py::register_sop`) -> `SOP library` (`sop`, `created_by="agent"`)
  - Decisions (`core/enterprise_records.py::create_record` for `DECISION`) -> `Strategy and board` (`decision`, `created_by="agent"`)
  - Evidence (`core/evidence_service.py::record_event`) -> `Evidence` (`evidence`, `created_by="agent"`)
  - Company exports (`core/company_setup/service.py::start_export`) -> `Exports` (`data_record`, `created_by="system"`)
  - Licence uploads (`core/company_setup/profile.py`) -> `Legal and licences` (`licence`)
  - Brand asset uploads (`core/company_setup/profile.py`) -> `Company profile` (`document`)
- **UI (`web/records_workspace.js`):**
  - Three-column desktop layout (left tree, center document list + multi-file drag-and-drop upload, right preview & version history panel), storage usage meter, mobile back-stack navigation, and CSRF/Bearer auth headers on both `GET` and mutating calls.

### R2 — One Login = One Company DB Lock, Email Normalization & Google Sign-In
- **Email Normalization (`core/auth.py::normalize_email`, `user_normalized_emails`):**
  - Lowercases all addresses; for `gmail.com` and `googlemail.com`, canonicalizes domain to `gmail.com`, strips `+tag`, and removes `.` in the local part.
  - Backed by DB `PRIMARY KEY` on `user_normalized_emails(normalized_email)` so duplicate registrations via aliases return `409` and logins across aliases resolve to the same account.
- **DB Single-Company Lock (`core/company_tenancy.py`, `core/company_setup/service.py`, `api_server.py`):**
  - `acquire_company_lock` claims unique `tenant_company_locks(tenant_id)` inside the same SQL transaction as `INSERT INTO companies`; concurrent parallel create calls raise `IntegrityError` -> rollback -> `409 ONE_COMPANY_PER_LOGIN`. Also enforced cleanly on `/api/companies/<cid>/activate` and released on company purge (`release_company_lock`).
- **Google OAuth & Settings (`api_server.py`, `web/ura_settings.js`):**
  - `GET /api/auth/oauth/google/config` requires both `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` before reporting `configured: true` / `status: "OK"` (otherwise `"NOT_CONFIGURED"`); uses only `openid email profile`.
  - `web/ura_settings.js` adds the `Companies` settings category explaining the one-login = one-company model.

### R3 — Editable Company Profile (`core/company_setup/profile.py`, `service.py`, `api.py`, `cockpit`, `ceo_chat`, `web/`)
- Extended sections supported via `PATCH /api/v1/companies/<id>` & read via `GET /api/v1/companies/<id>`:
  - `legal` (legal name, registration number, incorporation date/country, encrypted raw tax IDs in `settings_vault` with masked display requiring `>= 8` chars for last4)
  - `licences` (uploads to `Records -> Legal and licences`, 30/14/7-day reminders; expiring licences `<= 30 days` surface in `OwnerCockpit.build_snapshot()`)
  - `locations`
  - `websites` (multiple with purpose + IPv4/IPv6/redirect SSRF-guarded HTTP reachability check)
  - `social_accounts` (`co_worker_posts` refused with `403 AUTONOMY_REQUIRED` unless autonomy >= `A2`; credentials stored encrypted in `settings_vault` keeping only `vault:...` `secret_ref`)
  - `brand_assets` (logos stored in `Records -> Company profile`)
  - `tools`
- Field-level audit history (`GET /api/v1/companies/<id>/history`) and AI CEO re-plan events (`GET /api/v1/companies/<id>/ceo-events`, `OrganizationalMemory`, `ceo_chat.build_company_context`).

---

## 2. Acceptance Matrix (`B1`–`B13`)

| ID | Check | Status | Verification Evidence |
|---|---|---|---|
| B1 | 16 system folders, nested folder, immutable system delete/rename `403`, upload v1/v2, restore v1, rename, move, search, soft-delete + retention | PASS | `tests/test_prompt02_records_company.py::test_B1_folders_versions_restore_move_search_soft_delete` |
| B2 | Path traversal `../`, `/abs/path`, backslash & symlink escape rejected (`safe_tenant_join` & `assert_safe_existing_file` + HTTP) | PASS | `tests/test_prompt02_records_company.py::SafeJoinUnitTests` & `test_B2_path_traversal_and_abs_paths_refused_over_http` |
| B3 | Cross-tenant isolation across folders, docs, download, rename/move, delete | PASS | `tests/test_prompt02_records_company.py::test_B3_cross_tenant_isolation` |
| B4 | Staging upload with storage unconfigured -> honest `503 NOT_CONFIGURED` | PASS | `tests/test_prompt02_records_company.py::test_B4_staging_without_storage_returns_not_configured` |
| B5 | EICAR antivirus signature refused (`422 ANTIVIRUS_INFECTED`), zero bytes stored | PASS | `tests/test_prompt02_records_company.py::test_B5_eicar_antivirus_refuses_and_stores_no_bytes` |
| B6 | Oversized file upload refused (`413 FILE_TOO_LARGE`) | PASS | `tests/test_prompt02_records_company.py::test_B6_oversized_upload_refused` |
| B7 | Concurrent double `POST /api/v1/companies` -> one `201`, one `409 ONE_COMPANY_PER_LOGIN`, 1 active DB row | PASS | `tests/test_prompt02_records_company.py::test_B7_concurrent_double_create_company_enforced_in_db` |
| B8 | Gmail/Googlemail dot & `+tag` normalization + Google OAuth `NOT_CONFIGURED` status | PASS | `tests/test_prompt02_records_company.py::test_B8_gmail_normalization_and_google_oauth_status` |
| B9 | Editable company sections, masked tax ID, licence saved to Records, 30/14/7 reminders, Cockpit expiring risk, website check, agent auto-filing | PASS | `tests/test_prompt02_records_company.py::test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event` |
| B10 | Social `co_worker_posts` refused under low autonomy & allowed when raised; raw tokens never in DB company row/history | PASS | `tests/test_prompt02_records_company.py::test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event` |
| B11 | Field-level audit history + AI CEO event emitted & visible in `/ceo-events` | PASS | `tests/test_prompt02_records_company.py::test_B9_B10_B11_editable_company_cockpit_autonomy_secrets_history_ceo_event` |
| B12 | Records UI tree/preview/mobile-back, Settings -> Companies, Company Edit & Overview UI | PARTIAL / JSDOM PASS | `tests/prompt02_p2_browser_ui.js` passed (`PROMPT02_B12_JSDOM_UI_OK`); live Chromium Playwright (`tests/e2e/test_prompt02_records_company.spec.ts`) is `UNVERIFIED_ON_REAL_HOST` on Termux ARM64 (no Chromium binary installed) |
| B13 | Preservation & regression across Steps 1–11 + Prompt 01 + Security Hardening | PASS | `128 passed, 0 failed` (`test_prompt02_records_company.py`, `test_preservation_step10.py`, `test_step10b_fix_lane.py`, `test_final_p3_records_tree.py`, `test_final_p1_one_company.py`, `test_company_setup.py`, `test_company_deletion_export.py`, `test_enterprise_multi_company_controls.py`, `test_step11_p0_phase0.py`, `test_step11_p1_auth_people.py`, `test_step11_p5_company_runs_itself.py`, `test_prompt01_hotfix.py`) |

---

## 3. Environment Notes
- Migration `0045_step12_p2_records_company.sql` + `.down.sql` tested forward, down, and re-apply on SQLite (`MIGRATION_0045_SQLITE_FORWARD_DOWN_REAPPLY_OK 15`).
- Live PostgreSQL 16 and live Chromium Playwright E2E should execute in GitHub Actions / real host during OpenCode review & CI.
