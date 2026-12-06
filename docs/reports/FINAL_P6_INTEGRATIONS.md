# Final Phase 6 — Integrations, skills and mailbox

**Status:** IMPLEMENTED locally. Live provider credentials remain owner-supplied
and `NOT_CONFIGURED` until then.

## Existing, verified here
The integration surface from earlier steps is present and green:
- `core/nango_integration_runtime.py`, `core/connectors/`, `core/connectors.py`,
  `core/a2a_interoperability_runtime.py`, `core/governed_tool_registry.py`,
  `core/enterprise_integrations.py`.
- 85 tests passed: `test_nango_integration.py`, `test_a2a_interoperability.py`,
  `test_step11_p4_skills_connectors_a2a.py`,
  `test_step12_p4_scheduler_connectors.py`.

## Added
`core/skill_radar.py` — a licence/source gate before any skill is installed:
- unknown or missing licence is refused;
- copyleft/AGPL/unlicensed lands in `REVIEW`, never automatic adoption;
- duplicate name+version marks every copy `REVIEW`;
- installation requires explicit owner approval.

`core/mailbox_port.py` — a narrow `MailboxPort` protocol plus a deterministic
in-memory adapter (`send`, `list`, `read`, `mark_read`) with tenant isolation.
A real provider is still `NOT_CONFIGURED`; the in-memory port is for tests and
local runs and never claims to have sent mail externally.

## Verified
`tests/test_final_p6_skills_mailbox.py` — 6 passed. Integration regression:
23 passed before, 29 passed after.

## Open / not claimed
Live Nango/MCP OAuth, real mailbox provider, skill install execution, and a
scheduled radar scan. None are faked; they report not configured.
