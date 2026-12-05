# Final Phase 3 — Records folder tree

**Status:** IMPLEMENTED (local); file-byte auto-filing remains open.

## What was built
- `core/records_tree.py` derives a stable folder tree from the department and
  record type every record already has. Folder ids are `dept:Finance` and
  `dept:Finance/type:INVOICE`.
- `EnterpriseRecordsEngine.folder_tree()` and `.list_folder()` serve the tree and
  a folder's records, scoped by tenant and company.
- `GET /api/records/tree` and `GET /api/records/folder?folder=...`.
- Records workspace shows folder chips with counts and retention years; clicking
  a folder loads only that folder.
- Retention labels: audit/finance 7 years, people/customers/vendors 3 years
  (`RETENTION_YEARS`). Labels are advisory; no deletion happens automatically.

## Failing first → passing
Baseline with the pure module copied in had no engine methods:
`4 passed, 1 failed`. After: `5 passed`.

## Open / not claimed
- Auto-filing of uploaded file bytes into folders (records auto-classify from
  their own department/type; the file store still records metadata without
  storing bytes).
- Retention enforcement job (labels only today), legal hold, restore from a
  retention purge.
- Playwright coverage of the folder chips (UI smoke in CI).
- Filing rules learned from history; today filing is deterministic from fields.
