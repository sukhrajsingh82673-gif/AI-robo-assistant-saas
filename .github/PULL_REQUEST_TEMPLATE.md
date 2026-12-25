## Summary

Describe the single scope of this pull request. Reference any relevant ADRs (`docs/adr/`), gap-register IDs (`docs/reports/GAP_REGISTER.md`), or issues.

## Change Type

- [ ] Bug fix
- [ ] Feature / enhancement
- [ ] Security hardening / remediation
- [ ] Documentation / repository hygiene

## Honest Status Labels

Use only: `LIVE_VERIFIED`, `PARTIAL`, `SANDBOX`, `NOT_CONFIGURED`, `NOT_IMPLEMENTED`, `UNVERIFIED_ON_REAL_HOST`, `BROKEN`, `LOCAL_DRY_RUN`.

## Evidence Table

| Check / Acceptance Item | Command or Endpoint | Status | Output Summary |
| :--- | :--- | :--- | :--- |
| Failing test before fix | | | |
| Passing test after fix | | | |
| Preservation (`test_preservation_step10.py`, `test_step10b_fix_lane.py`) | | | |
| Report freshness (`scripts/check_generated_reports_fresh.py`) | | | |
| Whitespace (`git diff --check`) | | | |
| Secret scan | | | |

## Checklist

- [ ] One scope per PR; no unrelated code, workflow, or settings changes
- [ ] Failing test demonstrated before the fix (for code/behavior changes)
- [ ] Protected-path changes covered by one **unsigned** `security/fix_requests/fix-<id>.md` with real `pre_fix_sha256` from `origin/main`
- [ ] Nobody signed, attested, or altered historical `owner_signature` fields for the owner
- [ ] No secrets, tokens, API keys, pairing codes, or real tenant/customer data anywhere
- [ ] Honest status labels used (no claims of "production ready", "secure", or "better than human" without evidence)
- [ ] No `--admin` merge and no force-push
