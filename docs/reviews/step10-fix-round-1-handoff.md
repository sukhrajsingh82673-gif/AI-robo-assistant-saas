# Step 10 — Independent-Review Fix Round 1 (Antigravity Handoff)

Branch: `fixes/review-round-1` (from `step10-release-candidate` @ `1e07817`)
Reviewer source: OpenCode review on `review/step10-full` @ `535ea1b` (`docs/reviews/step10-full-review.md`, `docs/reviews/defect-list.json`)
Builder: Antigravity (this round)
Status: builder work complete; residual items are owner-only actions or need a design decision.

## Commits in this round (oldest → newest)
| Commit | Defect | Summary |
| :--- | :--- | :--- |
| `4060677` | DEF-016 | `fix-008`: seed parent tenant/company before persisting an executive mission (FK robustness) |
| `b2b0cc0` | DEF-008 | add `docs/operations/ONCALL_ROTA.md` (operations-readiness artifact) |
| `d0e718d` | DEF-014 | align OSS register numpy/pandas to requirement pins; add `psycopg2-binary` |
| `32cb2f7` | DEF-015 | correct `fix-007` `lines_changed` 16 → 14 (numstat confirmed) |
| `3b71fa1` | DEF-013 | deterministic byte-identical baseline regeneration (`core/readiness/preservation.py` `sort_keys=True`) |
| `cb3048e` | DEF-014/016 | relocate change requests into `security/fix_requests/`; add `test_step10_oss_register_consistency.py`; regenerate `GAP_REGISTER.md` |
| `0de59f7` | DEF-016/014 | reseal STEP1-5..9 baselines for `fix-008`/`fix-009` |

## Fixed (Antigravity-owned)
| Defect | Sev | Fix | Failing-first evidence | Status |
| :--- | :--- | :--- | :--- | :--- |
| DEF-016 | major | `fix-008` seeds parent tenant/company in `_persist_mission` | `test_21_…mission_planner_integration` fails under full-suite chunk_24 (FK `IntegrityError`) and passes alone; after fix chunk_24 repro = 100 passed, module = 40 passed | FIXED |
| DEF-008 | minor | new `docs/operations/ONCALL_ROTA.md` (required sections) | `validate_operations_readiness` no longer reports the missing-rota blocker; only owner drill items remain | FIXED |
| DEF-014 | minor | `fix-009` register numpy 2.2.0 / pandas 2.2.3 / add psycopg2-binary 2.9.9 (BOUNDARY) | new `test_step10_oss_register_consistency.py` fails on old register (numpy 2.5.5 vs 2.2.0, pandas 3.1.1 vs 2.2.3, psycopg2-binary missing), passes after | FIXED |
| DEF-013 | minor | `sort_keys=True` in baseline generator | worktree @ `1e07817`: before = 4 lines reordered; after = empty diff; double-run now byte-identical | FIXED |
| DEF-015 | minor | `fix-007` `lines_changed` 16 → 14 | `git show --numstat 951a909 -- core/db.py` = 14 added/0 deleted | FIXED (partial — see below) |

### DEF-015 note (fix-001 portion not reproducible)
The review claimed fix-001's documented failure was wrong and that reverting to `step10-baseline` yields `AttributeError: '_FakePgConn' object has no attribute 'cursor'`. Reverting only fix-001's source files to `4017ba8` and running `pytest -k TestFix001` reproduces the **documented** `AssertionError: ActionGateway missing Decimal-based _spend_amount_minor_units helper` / `BudgetGuard missing check_available` exactly. The documented text is therefore accurate; it was **not** changed (changing accurate docs to match an unreproducible claim would reduce accuracy). The AttributeError likely arises from a broader revert scope. Open for reviewer clarification only — no code/doc defect confirmed.

## Open / blocked (with reason)
| Defect | Sev | Owner | Why not fixed here |
| :--- | :--- | :--- | :--- |
| DEF-001 | blocker | Antigravity/design | Preservation integrity is a design tension: the sanctioned fix-lane model (`scripts/reseal_baselines_for_fix_lane.py`, used by `fix-001..007` and now `fix-008/fix-009`) updates baseline hashes to the post-fix tree, so baselines are post-fix snapshots, not a pure `4017ba8` anchor. Reverting to pure-anchor hashes makes the preservation contract fail for every authorized fix. Needs owner/design decision on the preservation model before changing. |
| DEF-002 | major | Antigravity/design | The generator intentionally skips `storage/` (runtime state). Freezing runtime storage hashes into a cryptographic baseline is unsafe; whether specific source-like `storage/` files should be tracked is a design decision. |
| DEF-003 | major | Antigravity(align)/Owner(decide) | Release-status contradictions live in owner-facing narratives (README `protected`, PUBLIC_GA report, V10 manifest). Aligning `protected` README requires a fix request + reseal; the GO/NO-GO call is an Owner decision. Not rewritten unilaterally. |
| DEF-004 | major | Owner (legal) | `LICENSE` is a legal instrument; cannot be authored by the builder. |
| DEF-005 | blocker | Antigravity(prep)/Owner(sign) | All 9 fix requests are structurally valid but unsigned. Strict fix-lane = FAIL on 18 `UNSIGNED_FIX_REQUEST` (OpenCode digest + Owner signature) — owner-only. |
| DEF-006 | major | Antigravity/design | SHA-pinning touches 12 workflow files; `ci.yml`, `codeql.yml`, `dependency-review.yml`, `scorecard.yml` are baseline-tracked (`pre_step10_working_tree_hardening`), so pinning breaks preservation unless resealed (entangled with DEF-001). Cannot validate GH Actions locally. Needs dedicated PR + design decision. |
| DEF-007 | blocker | Owner | `main` branch protection is a GitHub org setting; not changeable via repo code. |
| DEF-009/010/011/012 | blocker | Owner | Operator drills, 12 external-evidence items, hosted 7-day soak, 2/12 pilot criteria — external/owner actions. |
| DEF-017 | minor | Antigravity | Observation only: `EdgeGateway` trusts `X-Tenant-ID` but is **not** wired into the request path. No live exposure to fix; document as accepted observation. |
| DEF-018 | observation | CI/environment | Coverage of real PG16/Temporal/OpenBao/Keycloak/Playwright is CI-only; not a code defect. |

## Verification (this round)
- Preservation contract: `tests/test_preservation_step10.py` → 5 passed (after reseal).
- Step 10 suite + OSS guard: 56 passed.
- Step 1-9 regression slice (fix-001 baseline set): 100 passed.
- Fabric qualification module (DEF-016): 40 passed; full-suite chunk_24 repro: 100 passed.
- Fix-lane structural: `validate_fix_lane(strict=False)` → PASS (9 fixes, all structurally valid).
- Fix-lane strict: FAIL, 18 × `UNSIGNED_FIX_REQUEST` only (owner-blocked).

## Next (reviewer / owner)
1. OpenCode: re-review `fix-008`, `fix-009`, and the DEF-013 allowed-path change; set `opencode_review` digests.
2. Owner: sign `fix-001..fix-009`, enable `main` branch protection, supply `LICENSE`, drills, external evidence, hosted soak, pilot completion.
3. Owner/design: decide DEF-001/DEF-002 preservation model and DEF-006 SHA-pinning (then schedule a dedicated PR).
