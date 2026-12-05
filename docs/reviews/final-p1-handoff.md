# Final Phase 1 — Handoff (Builder, partial)

**Branch:** `final-operational`  
**Fix requests:** `fix-036` … `fix-038` (unsigned)

## Delivered
- **D1 enforced server-side.** `core/company_tenancy.py` records the primary
  company per tenant and refuses a second live company. `CompanySetupService.create_company`
  returns 409 `ONE_COMPANY_PER_LOGIN`; the activation path in `api_server.py`
  refuses a second creation.
- **Legacy accounts.** The oldest live company is marked primary in
  `tenant_primary_company`; the marker is idempotent and `rollback_primary`
  removes it. No destructive change to `companies`.
- **API.** `GET /api/companies` returns `is_primary`, `primary_company_id` and
  `can_create_company`.
- **Company menu.** The overview three-dot menu now offers **Company details**,
  **Export data** and **Delete company**; export opens the existing export/deletion
  flow at the export step.

## Failing first → passing
Baseline `dea03f4` with the tenancy module and test copied in (service not wired):
```
1 failed, 3 passed
FAILED test_second_company_is_refused_with_409
```
After:
```
4 passed
```

## Preservation
The one-company rule invalidated 11 legacy fixtures that created two or more
companies from the same login. `tests/test_company_setup.py` now seeds legacy
rows directly for duplicate/list/submit fixtures, and
`tests/test_company_onboarding.py` gives every test its own tenant. Assertions
are unchanged; `95 passed` across the company suites.

## Still open in Phase 1 (not claimed done)
- Account export and account deletion for the login (company export/delete
  already exist and are tested).
- Full company-details page fields (legal name, registration numbers, plan,
  usage, data class) — the menu opens the existing edit/details route.
- Export archive verification (tree mirror + hashes + expiring download) and
  the complete delete flow (typed name, re-auth, durable purge, signed
  certificate, vendor token revocation) against the new tenancy rule.
- Hide or simplify the company switcher when the login has one company.
- Playwright browser test for the three-dot menu and cross-tenant browser test.
  These need a browser runner; CI will execute them, locally they are
  `UNVERIFIED`.

## Rollback
`git revert` this commit. The tenancy marker can be removed per tenant with
`rollback_primary(conn, tenant_id)`; no company row is altered.

## Owner actions
Sign or reject `fix-036` … `fix-038`; run the browser/CI suite.
