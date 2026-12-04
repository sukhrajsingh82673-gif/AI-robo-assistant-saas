# Step 12 Phase 1 — Handoff (Builder)

**Branch:** `step12-launch-completion`  
**Fix request:** `fix-023` (protected files, unsigned)

## What changed
- `render.yaml`: `branch: ui-redesign` → `branch: main` (no deploy performed).
- `Dockerfile` + `docker/Dockerfile.api`: install hash-locked `requirements/core-pydantic2.txt` with `--require-hashes`.
- `core/baseline/health.py`: `/readyz` now reports `checks.workers` — `NOT_CONFIGURED` default, `EMBEDDED` when `ZONATA_EMBEDDED_WORKER=1`, `REACHABLE`/`UNREACHABLE` for configured `ZONATA_AGENT_WORKER_URL` / `ZONATA_BROWSER_WORKER_URL` (probed at `/healthz`). Unreachable configured worker → `503`.
- `tests/test_step11_p0_phase0.py`: drift test now expects `main` and still proves the gate fails on a stale `ui-redesign` branch.
- `tests/test_step12_p1_health.py`: worker readiness contract tests.
- `docs/DEPLOYMENT_IMAGES.md`: one image story, zero-cost worker options, paid-option note (not selected), rollback.

## Commands and real output
```
python3 scripts/check_deploy_drift.py --release-branch main
→ PASS (render branch main, 0 behind)

python3 -m pytest tests/test_step11_p0_phase0.py tests/test_step12_p1_health.py -q
→ 8 passed

python3 -m pytest tests/test_preservation_step10.py tests/test_step10a_gap_register.py \
  tests/test_step10b_fix_lane.py tests/test_step10g_launch_gate.py -q
→ 18 passed

python3 scripts/check_generated_reports_fresh.py
→ PASS
```
Fix lane: `23/23 structural, 0 signed`.

## Verification limits (honest)
- **Docker image builds and in-image imports:** `UNVERIFIED_ON_REAL_HOST` (no Docker on Termux). CI job `worker_images_build_and_import` is authoritative.
- **Pydantic 2 runtime:** local runtime is 1.10.27; the CI `core-pydantic2` group is authoritative. Code is dual-compatible at `core/llm/typed_output.py` (`model_validate` → `parse_obj`).
- S2's `regex=` claim was a false positive: `core/charter.py` uses the project field `pattern_regex`.

## Rollback
```bash
git revert <render-yaml-commit>
```
Restores `ui-redesign`; the drift gate fails closed again.

## Owner actions
1. Confirm the release branch (`main` by default) before deploy.
2. Sign or reject `fix-023` (Pydantic-2 images + worker readiness).
3. Choose the worker hosting option (embedded / second free service / paid).
4. Confirm a database backup and restore before any deploy.
