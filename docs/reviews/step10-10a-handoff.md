# OpenCode Handoff: Sub-Step 10A

## 1. Summary of Changes
- Branch: `step10-release-candidate` created from consolidated green `main` (`4017ba8`, tagged `step10-baseline`; `step9-final` kept at `bb1fdba`).
- Completed 10A.1 Preflight Gate Check and reported all gaps to Owner under Rule 0 Stop-and-Ask before coding:
  - Confirmed 4/4 `main` workflows (`45931419868`, `45931419960`, `45931419967`, `45931419905`) and `ci-evolution.yml` (`45339637149`) green; documented historical `ci-departments.yml` failure on `step7-departments` (`45371610067`) and unmerged Step 2/Step 3 remediation commits (`d25b13b..9674f85`, `5ea23d1`) queued for 10B Rule 85 fix requests.
  - Confirmed [`docs/security/PUBLIC_EXPOSURE_REPORT.md`](../../docs/security/PUBLIC_EXPOSURE_REPORT.md) and [`docs/security/OWNER_ROTATION_ATTESTATION.md`](../../docs/security/OWNER_ROTATION_ATTESTATION.md) on file; recorded `PUBLIC` GitHub visibility (`private: False`) and missing external audits as blocking gaps.
- Implemented cumulative Step 1–9 preservation extension (`core/readiness/preservation.py`, `security/protected_paths_step10.yaml`, `docs/baselines/STEP1-9_BASELINE.json` covering 2,364 files, `scripts/generate_step9_baseline.py`, `tests/test_preservation_step10.py`). Note: included pre-existing open-source hardening files already present in the working tree (`CODEOWNERS`, `codeql.yml`, `scorecard.yml`, `dependency-review.yml`, `SECURITY_POSTURE.md`, `README.md`, `SECURITY.md`, `.gitignore`, `dependabot.yml`, `ci.yml`, `protected_paths.yaml`, `STEP1-5..8_BASELINE.json`).
- Implemented data-driven Department Capability Status & Gap Register generators (`core/readiness/department_status.py`, `core/readiness/gap_register.py`, `scripts/generate_department_status.py`, `scripts/generate_gap_register.py`, `tests/test_step10a_gap_register.py`), generating [`docs/reports/DEPARTMENT_CAPABILITY_STATUS.md`](../reports/DEPARTMENT_CAPABILITY_STATUS.md) and [`docs/reports/GAP_REGISTER.md`](../reports/GAP_REGISTER.md) (126 open/non-live items: 51 launch-blocking, 75 non-blocking).
- Addressed internal reviewer (`01a0df61`) audit findings before commit: excluded `core/readiness/` from `DepartmentBasePort` non-test adopter count (`0` adopters), parsed `Sandbox=Yes` (`capability:workflow_engine`), removed premature reference to unbuilt `EXTERNAL_EVIDENCE_INDEX.md`, preserved interior `*` in markdown stripping, removed hardcoded Step 10 allowlist duplication in `preservation.py` with cumulative git-diff validation against `step10-baseline`, and enforced `category`/`source` validation + Markdown cell sanitization.

## 2. Verification Commands & Failing-First Proof
1. Initial failing-first run before Step 10A implementation:
   ```bash
   python3 -m pytest tests/test_preservation_step10.py tests/test_step10a_gap_register.py -q
   # -> 7 failed, 3 errors in 0.98s
   ```
2. Passing preservation + 10A acceptance + linter run after implementation & reviewer fixes:
   ```bash
   python3 scripts/generate_step9_baseline.py
   python3 scripts/generate_department_status.py
   python3 scripts/generate_gap_register.py
   python3 -m pytest tests/test_step6_preservation_contract.py tests/test_preservation_step7.py tests/test_preservation_step8.py tests/test_preservation_step9.py tests/test_preservation_step10.py tests/test_step10a_gap_register.py -v
   # -> 30 passed in 5.49s
   python3 scripts/anti_bypass_linter.py && python3 scripts/anti_evasion_linter.py
   # -> [PASS]
   ```

## 3. Claims & Invariants for Appendix A Verification
- `docs/baselines/STEP1-9_BASELINE.json` matches SHA-256 hashes on disk across all 2,364 listed Steps 1–9 paths (`3` `DYNAMIC_GENERATED_FILES` skipped cleanly without inflating `verified_files`).
- Zero protected Step 1–9 code modified by Antigravity in 10A (`core/readiness/` + new scripts/tests/policies pass `verify_step10_git_diff` against `step10-baseline` under `allowed_step10_paths` + `pre_step10_working_tree_hardening`).
- `GAP_REGISTER.md` regenerates identically byte-for-byte, captures seeded `NOT_CONFIGURED` capabilities, and raises `GapValidationError` when any row omits `clearing_action`, `category`, or `source`.
