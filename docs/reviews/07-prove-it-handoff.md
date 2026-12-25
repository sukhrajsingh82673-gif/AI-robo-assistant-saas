# Prompt 07 (Take 2) — Prove It: Staging Preflight Blocker Handoff

- **Branch:** `prove-it` (from `main` @ `2a25930`)
- **Staging URL probed:** `https://zonata-staging.onrender.com`
- **Verdict:** **STOPPED AT PREFLIGHT — `NOT_RUN` (Launch gate: `NOT_READY`, `go_emitted: false`)**
- **Product code changed:** Only one gap-register entry added in `core/readiness/gap_register.py` (`auth:register_ignores_company_name`, medium severity, non-blocking). Zero runtime/security code changes.

## Preflight Findings (Real Live HTTPS Probes)
- `GET https://zonata-staging.onrender.com/healthz` → **`200`** (`x-request-id: req_8fa87d81a6`, PostgreSQL `CONNECTED`, cold-start ~26s)
- `GET https://zonata-staging.onrender.com/readyz` → **`200`** (`database_dialect: "postgresql"`, `merkle_ledger: "INTEGRITY_VERIFIED"`)
- **BLOCKER (P3 FAIL):** deployed **`commit: "fa6ffcbfb18d7ce441f077372c30fcee59c7b37d"`** on **`branch: "ui-redesign"`** — **318 commits behind `main` (`2a25930`)** (`git merge-base --is-ancestor 2a25930 fa6ffcb` → false).
- Per Item 2 stop rule, S1/S2/S3 were **NOT_RUN** against staging and **no local run was substituted**.

## Item 0 — Local Dry-Run Archived
- Moved all prior local SQLite (no-model) results into `evidence/prove-it/local-dry-run/` via `git mv`.
- Renamed `docs/reports/PROVE_IT.md` → `evidence/prove-it/local-dry-run/LOCAL_DRY_RUN_PROVE_IT.md` with explicit **`LOCAL_DRY_RUN — NOT STAGING EVIDENCE`** header. It **cannot count toward G1–G8**.

## Item 1 — Why `fix-082.md` Exists
`core/readiness/preservation.py` (`verify_step10_git_diff`) treats **every** untracked or new file in the repository as a protected Step 1–9 change and fails `tests/test_preservation_step10.py` unless each path is listed in a `fix-<id>` request (and `scripts/reseal_baselines_for_fix_lane.py` records new `.py` files into `security/protected_paths.yaml` and `security/protected_paths_step10.yaml`). That is the sole reason a run-only prompt required an unsigned `fix-082.md` covering the evidence folder, report, runner script, test, gap register, and both `protected_paths*.yaml` files.

## Item 5 — Defect Logged
- **`auth:register_ignores_company_name`** (Medium severity, non-blocking): logged in `core/readiness/gap_register.py` and regenerated into `docs/reports/GAP_REGISTER.md`.

## Owner Action Required
1. Point Render service `zonata-staging` to branch **`main`** (`2a25930` or later).
2. Confirm migrations `0044`–`0049` are applied on Neon PG16 and `OPENROUTER_API_KEY` is configured on Render (`data_class = TEST`).
3. Verify `pilot_envelope.max_organizations` (`3`) leaves capacity for S1 (and later S2/S3).
4. Run Take 3 **S1 only** first to preserve the 50/day free OpenRouter quota.
