# Step 12 Phase 5 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-027` (unsigned)

## What changed
- **Pilot readiness aggregate (S12).** `core/pilot_readiness.py` reports the
  real pilot cap (`MAX_DESIGN_PARTNER_ORGS`, default 3 in pilot mode), active
  orgs/slots, SMTP configured flag, Google OAuth configured flag, and browser
  probe status. Authenticated `GET /api/pilot/readiness`
  (owner/admin/global-admin/executive).
- No value is invented: missing SMTP/OAuth/browser is reported as not
  configured/not available.

## Re-verified existing behaviour (not rebuilt)
- Pilot cap 3 is enforced at registration (`api_server.py` returns `403` when
  `active >= max_orgs` in pilot mode).
- SMTP has an honest delivery adapter (`core/auth.py`).
- Google OAuth endpoints already return `OAUTH_NOT_CONFIGURED` when creds are
  absent.
- Browser `SUBMIT`/`UPLOAD` actions and Playwright provider exist; the probe
  reports honest status.

## Commands and real output
```
python3 -m pytest tests/test_step12_p5_pilot.py -q
→ 6 passed

python3 -m pytest tests/test_restricted_pilot_operating_envelope.py tests/test_ports_contracts.py -q
→ 18 passed, 4 skipped

python3 -m pytest tests/test_step11_p1_auth_people.py tests/test_stage9_pilot.py \
  tests/test_step10f_pilot.py tests/test_step8g_pilot_readiness.py -q
→ 21 passed

python3 -m pytest tests/test_step3_browser_engine.py tests/test_browser_use_execution.py \
  tests/test_universal_browser_and_data_integration_qualification.py -q
→ 54 passed
```

## Owner actions
1. Sign or reject `fix-027`.
2. Supply SMTP and Google OAuth credentials to turn the honest flags green.
3. Keep the pilot cap at 3 unless a deliberate expansion is approved.
