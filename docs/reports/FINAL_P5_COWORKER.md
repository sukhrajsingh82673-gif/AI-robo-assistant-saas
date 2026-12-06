# Final Phase 5 — Co-worker node

**Status:** code and local tests verified; live browser/desktop are CI/owner only.

## Existing, verified here
`core/coworker/` already contains the node: computer-use engine, policy evaluator,
allowlists/kill switches, credential authority, human takeover, resource guards,
runtime supervisor, sub-workers, fleet node security, self-extension and DLP.
Relevant tests passed locally (**92 passed**):
- `test_coworker_fabric.py`, `test_coworker_autonomy_supervisor.py`
- `test_apple_terminal_security_coworker.py`, `test_browser_use_execution.py`
- `test_coworker_production_qualification.py`,
  `test_assistant_coworker_compound_mission.py`

## Requirement map
- Browser/desktop automation: `computer_use_engine.py`, `runtimes/`, `adapters/`.
- Sandbox terminal: `test_apple_terminal_security_coworker.py` (policy + guards).
- Vault/credential authority: `credential_authority.py`, `credential_masking_tracker.py`.
- Human takeover on CAPTCHA/2FA/payment/ToS: `human_takeover.py`,
  `escalation_router.py`, `defense_monitor.py`.
- Policy, allowlist, kill switch: `policy_evaluator.py`, `fleet/node_security_protocol.py`.
- Skill drafting: `self_extension.py` (`request_capability`).

## Not verified here
A real headed browser/desktop session with a human takeover; Playwright is not
available in Termux. This stays `UNVERIFIED` locally and must run in CI or on the
owner's machine. No fake browser result is recorded.
