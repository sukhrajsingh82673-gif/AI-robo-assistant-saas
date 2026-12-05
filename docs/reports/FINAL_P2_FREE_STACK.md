# Final Phase 2 — Free-stack runtime

**Status:** IMPLEMENTED (locally verified); live Render/Neon execution is
`UNVERIFIED_ON_REAL_HOST` until the owner deploys.

## Sleep-safe execution
Render free web services sleep after ~15 minutes. Nothing depends on an
in-process timer for correctness:
- `POST|GET /internal/tick` runs one `AutonomousDaemon.tick()` cycle. The existing
  leader lease (`LeaderElector`) makes overlapping calls safe, and jobs, outbox
  rows and leases are all in PostgreSQL, so a wake-up or restart resumes work.
- The endpoint requires `INTERNAL_TICK_TOKEN` (`X-Internal-Tick-Token` or Bearer).
  Without the variable it returns 503 `INTERNAL_TICK_NOT_CONFIGURED`; a wrong
  token returns 403. A single in-process lock returns 409 `TICK_IN_PROGRESS`
  instead of running two cycles at once.
- `.github/workflows/zonata-tick.yml` calls the endpoint every 5 minutes with
  `ZONATA_STAGING_URL` and `INTERNAL_TICK_TOKEN` repository secrets.

## Durable state and disk
- PostgreSQL (Neon) holds tenants, companies, jobs, leases, outbox and evidence.
  The container disk is never the source of truth; uploads already record
  metadata and refuse to pretend bytes were stored (`record_file`).

## Free-tier guard
`core/free_tier_guard.py` selects `ZONATA_PROFILE` (`free` default, `paid`) and
publishes the limits on `/readyz` (`free_tier`). `enforce()` refuses work above a
limit; there is no silent truncation.

| Limit | Free | Paid |
| --- | --- | --- |
| Request body | 10 MB | 64 MB |
| Upload | 40 MB | 512 MB |
| Export rows | 50,000 | 1,000,000 |
| Concurrent ticks | 1 | 4 |
| DB connections | 8 | 50 |

## Backups (free)
- Neon branch snapshots plus the built-in restore window; weekly off-site
  `pg_dump --format=custom` to the owner.
- Render is stateless; only environment secrets matter.
- Restore drill steps and the paid migration are in `MOVE_TO_PAID.md`.

## Verified locally
`tests/test_final_p2_tick.py` — 7 passed: guard limits, unknown-profile
fallback, 403/503/409 token paths, one real tick through a live HTTP server, and
`/readyz` exposing the profile. Before the change: 3 passed, 4 failed.

## Not verified here
Real Render sleep/wake timing, real Neon storage/compute ceilings, GitHub Actions
schedule firing, and actual $0 billing. Owner must confirm on the hosted stack.
