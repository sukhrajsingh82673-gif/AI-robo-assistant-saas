# Final Phase 3 — Handoff

**Branch:** `final-operational`  
**Fix:** `fix-040` (unsigned)

## Delivered
- Folder tree derived from department + record type (stable ids, counts, amounts).
- Tenant/company-scoped tree and folder listing in `EnterpriseRecordsEngine`.
- `GET /api/records/tree`, `GET /api/records/folder`.
- Records workspace folder chips with retention years and one-click filtering.
- Retention labels (7y audit/finance, 3y people/customer/vendor).

## Evidence
Baseline: `4 passed, 1 failed`. After: `5 passed`.

## Open
File-byte auto-filing, retention enforcement/legal hold, Playwright folder test.

## Rollback
Revert the commit; the new endpoints and chips disappear. No migration or data
change is involved because the tree is derived from existing rows.
