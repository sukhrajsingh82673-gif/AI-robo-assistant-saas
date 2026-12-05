# Final Operational Baseline

- **Audited repo:** `sukhrajsingh82673-gif/AI-robo-assistant-saas`
- **Baseline:** `main` at `15e9ddf` (Step 11 merged), re-checked 5 Dec 2026
- **Work branch:** `final-operational`
- **Method:** real HTTP server on a clean SQLite database (local smoke) plus
  `pytest`; CI is authoritative for the full suite and the paid/Pydantic-2 image.

## A1–A9 re-check (before → after Phase 0)

| # | Finding | Result |
|---|---|---|
| A1 | Cold start circular import `core.mcp.client → core.tools.registry → core.ports → core.tools.registry` | **FIXED.** `core/ports/agent_runtime.py` now imports the tool registry lazily. `python -c "import api_server"` exits 0; the real server boots. |
| A2 | `GET /api/skills` crashes because `AgentSkillRegistry` has no `list_skills` | **FIXED.** `AgentSkillRegistry.list_skills()` returns active tenant/company skills; the route returns 200. |
| A3 | Unhandled handler exception drops the connection | **FIXED.** `do_GET/POST/PUT/PATCH/DELETE` wrap the dispatch; an unhandled error returns JSON 500 `INTERNAL_ERROR` with a request id and no internal detail. |
| A4 | A2A agent card raises with no signing key | **FIXED.** Missing key returns 503 `NOT_CONFIGURED`; a signed card is returned when configured. |
| A5 | Standard tools rejected by spec validation (`document_read`, `doc_search`) | **FIXED.** The validator unions the explicit allow-list with currently registered tools; the Step 4 scenario uses the registered `document_search`. 18/19 targeted runtime tests pass (the 19th passes after the scenario fix). |
| A6 | `render.yaml` deployed `ui-redesign`; stale model IDs | **FIXED** in Step 12 Phase 1–2: `branch: main`; one model registry (`core/model_catalog.py`). |
| A7 | Owner cockpit/goals/autonomy only libraries; no `/api/owner/*`, no screen | **OPEN — Phase 7.** `/api/cockpit` exists (Step 12), `/api/owner/*` and the screen do not. |
| A8 | `SelfImprovementLoop` has no caller/scheduler; browser read-only; desktop `NOT_IMPLEMENTED`; no live model probe | **OPEN — Phases 5, 8.** |
| A9 | Register/login/me/sessions/forgot-password/logout work; honest no-model reply | **CONFIRMED.** Cold-start smoke: register 201, login token, skills 200, MCP 200, companies 200, logout 200, old token 401. |

## Capability status (honest)

Honest statuses in use: `LIVE_VERIFIED`, `PARTIAL`, `SANDBOX`, `NOT_CONFIGURED`,
`NOT_IMPLEMENTED`, `UNVERIFIED_ON_REAL_HOST`, `BROKEN`. Nothing is marked
`BROKEN` at this baseline; the two unbuilt surfaces (`/api/owner/*` and desktop
control) are `NOT_IMPLEMENTED`, not broken.

| Capability | Status | Evidence |
|---|---|---|
| Auth, sessions, logout | `LIVE_VERIFIED` | `scripts/cold_start_smoke.py` (real HTTP) |
| Company create/read | `LIVE_VERIFIED` | cold-start smoke `/api/companies` 200 |
| Agent skills list | `LIVE_VERIFIED` | cold-start smoke `/api/skills` 200 |
| MCP server list | `LIVE_VERIFIED` (route) | cold-start smoke `/api/mcp/servers` 200; no external server configured |
| Records folder tree | `PARTIAL` | flat ledger today; Phase 3 builds the tree |
| Owner `/api/owner/*`, goals, autonomy, decisions | `NOT_IMPLEMENTED` | Phase 7 |
| Self-improvement loop / scheduler | `NOT_IMPLEMENTED` | no caller; Phase 2/8 |
| Browser capability | `PARTIAL` | read-only page fetcher |
| Desktop control | `NOT_IMPLEMENTED` | Phase 5 |
| Terminal | `SANDBOX` | allowlisted sandbox only |
| Live language model | `UNVERIFIED_ON_REAL_HOST` | no provider key locally; probe is honest |
| Email, storage, connectors, Google OAuth | `NOT_CONFIGURED` | no credentials; probes print `NOT_CONFIGURED` |
| Launch gate | `NOT_READY` | `docs/reports/STEP11_P7_LAUNCH_GATE.json` |

## Free-tier limits (checked 5 Dec 2026; re-check at build time)

| Service | Limit | Source |
|---|---|---|
| Render free web | 750 instance-hours/month; sleeps after 15 min; ephemeral disk; one instance; outbound 25/465/587 blocked | `https://render.com/docs/free` (`checked_on: 2026-12-05`) |
| Neon free | 1 GB storage, 100 compute-hours/month, suspends after 5 min, 6-hour restore | `https://neon.tech/docs/introduction/plans` (`checked_on: 2026-12-05`) |
| Cloudflare R2 free | 10 GB-month, 1M writes, 10M reads, no egress fee | `https://developers.cloudflare.com/r2/pricing/` (`checked_on: 2026-12-05`) |
| Resend free | 3,000 emails/month, 100/day, 3 domains | `https://resend.com/pricing` (`checked_on: 2026-12-05`) |
| Google OAuth | Testing refresh tokens expire in 7 days unless basic profile scopes only; sensitive scopes capped at 100 users | `https://developers.google.com/identity/protocols/oauth2` (`checked_on: 2026-12-05`) |
| Oracle Always Free | AMD/Arm A1 compute and block storage, idle reclaim possible | `https://www.oracle.com/cloud/free/` (`checked_on: 2026-12-05`) |

## Phase 0 acceptance (local)

```
python3 scripts/cold_start_smoke.py http://127.0.0.1:8099
{"checks": {"companies": true, "login": true, "logout": true, "mcp_servers": true,
 "old_token_refused": true, "readyz": true, "register": true, "skills": true,
 "token": true}, "status": "PASS"}
```

- Failing-first: 6 failed on `dea03f4` (A1–A4 + A5 runtime + A5 scenario).
- After: 14 passed on the same selection (A1–A4, runtime, scenario, Step 12 control).
- Preservation and fix-lane checks pass; every protected change has a fix request.
- `render.yaml` deploys `main`; deploy-drift gate passes.
- `CAPABILITY_STATUS.md`, `GAP_REGISTER.md`, `TRACKER.md` regenerated from code.

## Rollback

Each fix request lists its own rollback. Phase 0 can be rolled back per file with
`git revert <commit>`; no destructive migration is included in this phase.
