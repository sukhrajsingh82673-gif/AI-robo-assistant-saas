# Final Phase 7 — Owner cockpit

**Status:** IMPLEMENTED locally; the screen is wired at `/owner`.

## Delivered
- `OwnerCockpit.owner_view(view)` returns four owner views from the stored
  snapshot (building one when none exists):
  - `cockpit` / `snapshot` — full snapshot;
  - `cash` — cash, revenue, expenses, profit, 30-day forecast, currency;
  - `decisions` — decisions waiting on the owner and the open count;
  - `autonomy` — owner-only controls (spend approval, irreversible actions,
    human takeover).
- `GET /api/owner/{cockpit|cash|decisions|autonomy}` behind the owner/executive
  role check, with `404 UNKNOWN_OWNER_VIEW` for anything else.
- `web/owner_cockpit_workspace.js` renders the cash, decisions and autonomy cards
  and shows an honest `403` message when the role is missing. Routed by
  `web/app.js` at `/owner` and included from `index.html`.

## Verified
`tests/test_final_p7_owner_api.py` + `tests/test_step12_p3_cockpit.py`: 12 passed.
Before: 5 failed (no owner views, no route, no screen). Existing cockpit tests:
7 passed before.

## Open / not claimed
A real browser screenshot and a signed-in owner token check are for CI/owner;
no new money math is invented — every number is the stored snapshot.
