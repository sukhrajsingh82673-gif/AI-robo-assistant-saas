# PR: Prompt 03 settings truth pass

## Summary
This PR closes the last honesty gap in the Prompt 03 settings control centre:

- separates settings with a **registered behaviour test** from settings that merely name an enforcement symbol;
- shows the split in `/api/settings/v2/enforcement-report` and on the Control coverage page;
- keeps the existing `NOT_APPLIED` save semantics and the legacy `enforced` ratchet total;
- adds regression evidence that company export is not broken by a settings lookup outage;
- records five still-untested behaviours and two review/CI gaps in the generated gap register.

No settings were newly enforced by this PR. No release claim is made for the 149 wired-only settings.

## Truth counts
```text
total                    330
enforced (tested)         10
wired, not yet tested    149
locked by platform         6
not applied yet          159
action                     2
hidden                     4
```

The ten tested settings are: `ai_max_output_tokens_summarising`, `usage_daily_tokens_cap_department`, `usage_token_cap_action`, `agent_disabled_types`, `agent_behavior_preset`, `wf_max_concurrent_agents`, `coworker_enabled`, `files_max_upload_mb`, `ai_prompt_injection_guard`, and `cost_global_budget_monthly`.

## Export finding
The earlier `export 500` came from `/api/settings/v2/export`, not the company export endpoint. `GET /api/v1/companies/<id>/export` returns the generated PDF/ZIP even when both settings lookup paths are patched to raise `RuntimeError`. The new regression test proves that behaviour; no export endpoint change was required.

## Known gaps
The gap register now records:

- antivirus upload, co-worker working hours, terminal allow-list, records retention, and user-scope override precedence lack automated behaviour tests;
- CI-only PostgreSQL test credentials remain hardcoded at `.github/workflows/ci.yml` lines 360, 361, and 370;
- the `fix-073` review was authored by the same tool that wrote the fix.

These are not silently relabelled as enforced.

## Verification
Prompt 03:
```text
11 passed in 65.55s
```

Prompt 03b plus the new truth/export test:
```text
10 passed in 28.19s
```

Coverage ratchet and settings suites:
```text
107 passed in 97.22s
```

Preservation Steps 6-10, fix lane, gap register:
```text
37 passed in 102.43s
```

Prompt 02 records/company and UI shell:
```text
26 passed in 79.50s
```

Build and generated truth:
```text
npm run build
BUILD_EXIT=0

python3 scripts/check_generated_reports_fresh.py
Generated report freshness: PASS
```

The shell tool caps one command at 120 seconds, so the requested gates were run in the separate groups above after the final edit and reseal. The final fix-lane structural check is PASS.

## Not included
- No sign, attestation, merge, push, or PR creation.
- No PostgreSQL 16 run in this pass; the PostgreSQL 18.7 evidence from `fix-073` is unchanged.
- No live CI or real Chromium verification.

## Rollback
Revert this commit and restore the previous protected baselines:
```bash
git revert <commit>
git checkout <previous> -- docs/baselines security/protected_paths.yaml security/protected_paths_step10.yaml
python3 scripts/check_generated_reports_fresh.py
```
The settings registry and UI then return to the prior `ENFORCED` label. No data migration is involved.
