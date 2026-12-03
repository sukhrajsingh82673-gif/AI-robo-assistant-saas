# Step 11 Phase 6 — Self-Improvement and Governed Releases

Status: **IMPLEMENTED (library + persistence + tests)**. Live GitHub delivery,
real canary traffic and a 7-day loop run remain external.

## What was built (additive)

| Capability | Module |
|---|---|
| Seeded failure → proposal → audits → dual control (no hot edit) | `core/evolution/release_manager.py` (`ReleaseManager`) |
| Forbidden-target refusal (evals / gates / authority / loop / auth / migrations) + reverse-engineering refusal | `core/evolution/release_manager.py` |
| Semantic versioning MAJOR.MINOR.PATCH + release ledger | `evolution_releases` (migration `0043`) |
| Auto-rollback when a release regresses metrics | `ReleaseManager.evaluate_release` |
| Loop that routes failures but can never activate | `core/evolution/loop.py` (`SelfImprovementLoop`) |
| Acceptance suite | `tests/test_step11_p6_self_improvement.py` (6 tests) |

The loop builds on the existing `SelfEvolutionPipeline` (static analysis →
security → digital twin → dual control) and the existing
`EvolutionSafetyEngine` kill switch. `EVOLUTION_ENABLED` follows the repository
default of **off**; nothing runs unless an owner enables it.

## Acceptance mapping

- **Off by default**: `test_01` shows `propose_from_failure` raises
  `EvolutionSuspendedError` when `EVOLUTION_ENABLED` is false.
- **Correct path, not a hot edit**: `test_02` seeded failure yields a
  `DUAL_CONTROL` proposal with static/security/simulation passes and
  `ready_for_owner_signoff`, and **no** `ACTIVE` release.
- **Cannot change eval/gate/authority**: `test_03` refuses targets under
  `core/evals/`, `core/gates/`, `core/authority/`, `core/readiness/`,
  `core/evolution/`, `api_server.py`, `migrations/`, and refuses reverse
  engineering / proprietary source.
- **Versioning**: `test_02` produces `0.0.1` then `0.0.2` for the same component.
- **Dual human control**: `test_04` denies a single approver for a governance
  target (`DUAL_CONTROL_VIOLATION`) and succeeds with two distinct humans; a
  normal component needs one.
- **Auto-rollback**: `test_05` rolls a release back when error rate rises /
  eval score falls / p95 regresses >10%, and keeps a healthier release.
- **Loop never activates**: `test_06` proposes one failure, refuses another
  forbidden one, leaves the proposal in `DUAL_CONTROL`, and returns
  `SUSPENDED` when evolution is disabled.

## Verification

```
pytest tests/test_step11_p6_self_improvement.py   -> 6 passed
pytest tests/test_preservation_step10.py          -> 5 passed
```

## Not done here (owner / external gates)

- Real GitHub PR / merge / deploy of a proposed fix (needs repo credentials).
- Live canary traffic and a real 7-day self-improvement cadence.
- Owner dual-control signing in production identity (the flow is enforced but
  the real signers are external).
