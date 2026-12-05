# Move ZONATA to a paid plan

The product runs at **$0/month** on Render Free + Neon Free (see
`deploy/free_tier/FREE_TIER_DEPLOYMENT_RUNBOOK.md`). This file is the upgrade
path the owner runs when the free tier is no longer honest.

## Move when any of these is true
- Response latency after idle is unacceptable (Render free sleeps after ~15 min).
- The database approaches the Neon free storage/compute limit, or backups must be
  point-in-time rather than branch snapshots.
- More than one durable worker or more than ~8 database connections are needed.
- A customer contract requires an SLA, private networking or a data-processing
  addendum that the free tiers do not offer.
- `ZONATA_PROFILE=free` refuses real work (see `core/free_tier_guard.py`).

## Target paid stack
| Layer | Free now | Paid target | Why |
| --- | --- | --- | --- |
| Web | Render Free (sleeps) | Render Starter ($7/mo) | always-on, no cold start |
| Worker | in-process | Render Background Worker ($7/mo) | isolated long jobs |
| Database | Neon Free | Neon Launch (usage-based) | PITR, more storage/compute |
| Scheduler | GitHub Actions cron | Render cron job | no 5-minute minimum |
| Object storage | none / DB | S3-compatible bucket | real file storage |

## Steps
1. Create the Neon paid project and restore the latest branch into it
   (`Neon Console → Branches → Restore`). Verify row counts on `tenants`,
   `companies`, `users`, `evidence_ledger`.
2. Deploy Render Starter from `render.yaml`, set `ZONATA_PROFILE=paid`,
   `ZONATA_EMBEDDED_WORKER=0`, and point `DATABASE_URL` at the paid project.
3. Deploy the background worker with the same `DATABASE_URL` and image.
4. Replace the `zonata-tick` GitHub Action with a Render cron job that calls
   `POST /internal/tick` with `INTERNAL_TICK_TOKEN` (keep the token secret).
5. Turn on Neon PITR and a daily logical backup to the object bucket. Record the
   restore drill result in the launch packet.
6. Remove the free-tier guards only after the paid stack is green:
   `ZONATA_PROFILE=paid` raises `core/free_tier_guard.py` limits, but the
   `/internal/tick` token and leader lease stay.
7. Update `docs/reports/FINAL_BASELINE.md` and the capability status honestly.

## Rollback
Keep the free Neon branch and the previous Render service until the paid stack
passes the smoke test. DNS/URL can be switched back in minutes; no code change is
needed because the profile is environment-driven.

## Backups today (free)
- **Neon:** branch snapshots and the built-in restore window; run
  `pg_dump --format=custom` to the owner's machine weekly and store it off-site.
- **Render:** stateless container; nothing to back up beyond environment secrets.
- **Evidence:** `evidence_ledger` and exports live in PostgreSQL and follow the
  Neon backup policy.
