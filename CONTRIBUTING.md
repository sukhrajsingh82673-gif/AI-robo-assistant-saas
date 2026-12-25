# Contributing to ZONATA

All contributions must follow the repository's governance, honesty, and verification rules.

## Roles

| Role | Responsibility |
| :--- | :--- |
| **Builder** (e.g. Antigravity) | Implements a single scoped change on a dedicated branch from `main`, writes failing-first tests, opens the PR, and documents evidence honestly. Never signs owner approvals or merges with `--admin`. |
| **Reviewer / Supervisor** (e.g. OpenCode) | Independently verifies the diff, reruns acceptance tests, checks security/governance boundaries, and posts PASS/FAIL findings without modifying protected owner records. |
| **CI (GitHub Actions)** | Runs the authoritative checks (PostgreSQL 16 RLS suites, full pytest suite, Phase 0, Phase 7, security scans). |
| **Owner (Human)** | Holds all reserved decisions: merges, owner signatures/attestations, licence selection, credential provisioning, and release authorization. |

## Core Rules

1. **One scope per PR:** Branch from `main` using a descriptive branch name (e.g. `feat/<topic>`, `fix/<issue>`, `docs/<topic>`). Do not bundle unrelated refactors, workflow edits, or generated drafts into the same PR.
2. **Failing test first:** For bug fixes and new behavior, demonstrate the test failing before the fix and passing after it. Include exact commands and short real output in the PR evidence table.
3. **Fix lane for protected paths:** Any change to a file covered by `security/protected_paths*.yaml` or `docs/baselines/` requires a single new **unsigned** fix request at `security/fix_requests/fix-<id>.md` using the next free ID (never reuse an ID), with real `pre_fix_sha256` values from `git show origin/main:<path> | sha256sum` and `post_fix_sha256` matching the file on disk. Reseal baselines once using `scripts/reseal_baselines_for_fix_lane.py`.
4. **Nobody signs for the owner:** Never fabricate, edit, backfill, or automate `owner_signature` fields or attestations. Leave `owner_signature.signed: false` for the human owner.
5. **No `--admin`, no force-push:** Do not bypass branch protection, use `gh pr merge --admin`, or force-push shared branches.
6. **Honest statuses (Truth Rule):** Never present simulated, local dry-run, or fallback output as live verification. Use the repository status vocabulary: `LIVE_VERIFIED`, `PARTIAL`, `SANDBOX`, `NOT_CONFIGURED`, `NOT_IMPLEMENTED`, `UNVERIFIED_ON_REAL_HOST`, `BROKEN`, `LOCAL_DRY_RUN`.
7. **No secrets or real customer data:** Never commit, log, paste into issues/PRs, or hardcode keys, tokens, passwords, pairing codes, or real tenant data.
8. **Test isolation:** Tests must write only to temporary paths (`tmp_path`, `tempfile`, `ZONATA_DB_PATH`) and must never mutate tracked files or databases.

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm ci
```

## Verification Checklist Before Opening a PR

```bash
# 1. Diff whitespace & freshness checks
git diff --check
python3 scripts/check_generated_reports_fresh.py

# 2. Bytecode, frontend syntax & AST security linters
npm run build
python3 scripts/anti_evasion_linter.py
python3 scripts/anti_bypass_linter.py

# 3. Preservation & fix-lane checks
python3 -m pytest -q tests/test_preservation_step10.py tests/test_step10b_fix_lane.py

# 4. Full pytest suite (isolated SQLite mode)
env -u DATABASE_URL -u DATABASE_URL_UNPOOLED ZONATA_DB_DIALECT=sqlite ZONATA_TEST_MODE=1 \
  python3 -m pytest -q

# 5. UI smoke gate (when UI or routes are touched)
npm run test:ui
```

## Pull Request Process

1. Complete `.github/PULL_REQUEST_TEMPLATE.md`, including the evidence table.
2. Check that only intended files are staged (`git status --short` and `git diff --stat origin/main..HEAD`).
3. Wait for required GitHub Actions CI checks and independent review before owner merge.
