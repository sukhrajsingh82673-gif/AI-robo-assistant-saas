---
fix_id: fix-NNN
title: "Short factual title of the minimal defect fix"
created_at: "YYYY-MM-DDTHH:MM:SSZ"
status: "IMPLEMENTED"
protected_files:
  - path: "core/example.py"
    pre_fix_sha256: "<64-hex sha256 at step10-baseline>"
    post_fix_sha256: "<64-hex sha256 after minimal fix>"
failing_first_test:
  test_file: "tests/test_step10b_fix_regressions.py"
  command: "python3 -m pytest tests/test_step10b_fix_regressions.py -k TestFixNNN -v"
  exit_code_before: 1
  observed_failure: "Exact observed assertion/exception message before fix"
minimal_diff:
  summary: "Exact description of the surgical fix; zero refactors or formatting sweeps."
  lines_changed: 0
regression_before:
  command: "python3 -m pytest ... -q"
  passed: 0
  failed: 0
  exit_code: 0
regression_after:
  command: "python3 -m pytest ... -q"
  passed: 0
  failed: 0
  exit_code: 0
internal_reviewer_audit:
  status: "PENDING"
  reviewer_agent_id: null
opencode_review:
  status: "PENDING_EXTERNAL_OPENCODE_REVIEW"
  reviewer: null
  review_digest: null
owner_signature:
  signed: false
  signer: null
  signature_digest: null
  status: "PENDING_OWNER_SIGNATURE"
---

# Rule 85 Change Request: fix-NNN

## 1. Defect Description
Describe the exact failure or security gap observed on Steps 1-9 baseline.

## 2. Failing-First Test Evidence
Paste the exact failing command and summary observed prior to editing protected code.

## 3. Minimal Diff Justification
Confirm zero refactors, zero formatting sweeps, and zero unrelated modifications.

## 4. Before & After Regression (Steps 1 to 9)
Record exact pre-fix and post-fix regression test results.

## 5. Independent Review & Owner Sign-Off
Must carry independent OpenCode verification digest and Owner signature before merge/go-live.
