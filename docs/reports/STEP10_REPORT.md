# Antigravity Step 10: Release-Candidate Qualification & Go-Live Gate Report

**Branch:** `step10-release-candidate`  
**Baseline:** `step10-baseline` = `4017ba8`  
**10A commit:** `417723e`  
**Evaluated:** 2026-11-29  
**Launch status:** `NOT_READY`  
**Automated GO emitted:** `false`

> The gate never emits `GO`. Its strongest possible result is
> `READY_FOR_OWNER_GO_DECISION`. External audits, the hosted 7-day soak,
> pilot signatures, and the final go/no-go decision remain owner actions.

## 1. Executive Summary

Step 10A is committed and independently reviewed as **PASS**. Steps 10B–10G are
implemented in this change set with automated tests. Branch CI run `46224944447`
boots the main integration cell and passes cross-step contracts; the only red
job is the Rule 85 fix lane because `fix-001..fix-007` remain unsigned. The
7-day hosted soak, external evidence, operations drills, and pilot gate are
**not** complete. The launch gate therefore returns **NOT_READY** with
**63 blockers** and `go_emitted: false`.

| Sub-step | Implementation | Automated tests | Gate status | Remaining blocker |
| :--- | :---: | :---: | :--- | :--- |
| 10A | Committed `417723e` | `10 passed` | **PASS** | None |
| 10B | This change set | `55 passed` (Step 10 suite) | **CONDITIONAL** | 7 fix reviews/signatures |
| 10C | This change set | Included above | **FAIL** | 7-day hosted soak not run |
| 10D | This change set | Included above | **FAIL** | 0/12 external evidence supplied |
| 10E | This change set | Included above | **FAIL** | 6 drills not run |
| 10F | This change set | Included above | **FAIL** | 2/12 pilot criteria pass |
| 10G | This change set | Included above | **FAIL** | 63 launch blockers |
| 10H | This report | `55 passed` + legacy `72 passed` | **NOT_READY** | Owner/external evidence |

## 2. Sub-Step 10A — Preflight, Preservation & Gap Register

- Commit `417723e` contains the Step 1–9 baseline extension, generated gap
  register, baseline generators, and the pre-existing open-source hardening.
- Independent review: `docs/reviews/step10-10a-review.md` → **PASS**.
- `STEP1-9_BASELINE.json`: `2,361` verified entries + `3` dynamic skips =
  `2,364` total.
- 10A tests: `10 passed`.
- Generators regenerate byte-identically; preservation diff passed with `31`
  allowed changes.
- Main `4017ba8` had four successful GitHub Actions runs. At evaluation time the Step 10 branch
  still had **zero** runs.

## 3. Sub-Step 10B — Fix Lane, Integration Environment & Contracts

### Implemented
- `core/readiness/fix_lane.py`, `scripts/check_fix_lane.py`, and
  `security/fix_requests/fix-001..fix-007.md`.
- `core/readiness/integration_env.py`: Compose validation, pinned-image and
  plaintext-secret checks, tenant/company bootstrap, durable spend budgets, and
  process-local flag hydration.
- `docker/docker-compose.integration.yml`, isolated status cell, DB role init,
  OpenBao/Keycloak config, and `.github/workflows/ci-step10.yml`.
- Additive migrations `0036`/`0037` for spend budgets and company-scoped agent
  certification.
- One-shot `zonata-migrate` Compose service applies the base schema plus
  `0036`/`0037` with the migrator role before API, worker, and harness start.

### Review blockers addressed
| Blocker | Fix |
| :--- | :--- |
| B1 process-local flags/caps | `ensure_integration_bootstrap()` in API and worker; `fix-006` |
| B2 status probe missing deps | probe imports moved out of Compose validator; stdlib-only path; host mapping |
| B3 main stack never booted | CI boots the main Compose cell, waits for `/readyz`, captures logs, tears down |
| B4 plaintext CI credentials | trust auth for CI Postgres; KMS generated in-step |
| B5 psql interpolation in `DO` | `format(...)` + `\gexec` role creation |
| B6 no branch CI | **Fixed** — run `46224944447`: integration cell and cross-step jobs pass; only the Rule 85 fix lane is red pending signatures |
| B7 fresh-database kill switch | **Fixed** — `enterprise_killswitch_matrix` added to base schema; `fix-007` |

### Evidence
- Step 10 suite: **`55 passed`**; legacy targeted regression: **`72 passed`**.
- Anti-bypass linter: **PASS**.
- Anti-evasion linter: **PASS**.
- Branch CI run `46224944447`: **integration environment PASS**, **cross-step
  contracts PASS**; the Rule 85 fix lane fails only on unsigned fix requests.
- Integration boot uses an ephemeral dev-mode OpenBao (unsealed, CI-generated
  root token) and applies the base schema, `0036`/`0037`, API-owned tables, and
  `outbox_events` with the migrator role before API readiness.
- `scripts/check_fix_lane.py`: exits `1` only because `fix-001..fix-007` await
  external OpenCode approval digests and owner signatures.
- 10B review remains **FAIL** until signatures are resolved; see the
  addendum in `docs/reviews/step10-10b-review.md`.

## 4. Sub-Step 10C — Lifecycle & Soak

- `core/readiness/lifecycle.py`: restart-safe append-only JSONL recorder,
  event-id deduplication, secret-leak detection, approval-bypass detection,
  Compose command builders, HTTP health probes, and fail-closed command
  execution.
- `scripts/step10_lifecycle.py`: `up`, `down`, `reset`, `health`, `soak`,
  `status`.
- `scripts/run_soak.py`: restart-safe soak entry point.
- Local short soak against a real local HTTP endpoint: **PASS**, `24` events,
  `0` duplicate event ids, `2s` observed. The local 2-second artifact is
  intentionally not retained as qualification evidence.
- **Not done:** the required hosted 7-day soak. The gate correctly rejects the
  2-second local run.

## 5. Sub-Step 10D — External Evidence

- `core/readiness/external_evidence.py`: parses the owner-maintained index and
  fails closed on missing, unowned, unsupplied, future-dated, or expired rows.
- `docs/reports/EXTERNAL_EVIDENCE_INDEX.md`: all 12 required rows are
  `NOT_SUPPLIED`, each with an accountable owner role.
- Validator result: **FAIL**, `0/12` supplied, `12` blockers.
- No evidence was fabricated.

## 6. Sub-Step 10E — Operations

- Ten runbooks under `docs/operations/`: database restore, regional failover,
  queue drain, provider outage, security incident, key compromise, customer
  communications, rollback, on-call escalation, and backup/restore drill.
- `docs/operations/ONCALL_ROTA.md` names the required paging/escalation fields;
  the paging provider remains `UNASSIGNED`.
- `docs/operations/DRILL_RESULTS.json`: six drills, all `NOT_RUN`.
- `core/readiness/operations_readiness.py` generates
  `docs/operations/OPERATIONS_READINESS_REPORT.md`.
- Validator result: **FAIL**, `25` blockers.

## 7. Sub-Step 10F — Pilot

- `core/readiness/pilot_readiness.py` evaluates 12 criteria from artifacts, not
  hardcoded booleans. It never emits `GO`.
- Toolkit added: `PILOT_TOOLKIT.md`, `PILOT_TERMS.md`, `SUPPORT_RUNBOOK.md`,
  `INCIDENT_COMMS.md`, `DPIA_PILOT_TEMPLATE.md`,
  `SECURITY_QUESTIONNAIRE.md`, `EXIT_PLAN.md`, and
  `PILOT_EVIDENCE_PACK.md`.
- Current result: **NOT_READY**, `2/12` criteria pass (`CRIT-01` baseline and
  `CRIT-11` charter template). Missing shadow-mode, kill-switch, exit, SOC 2 /
  ISO, tax, RLS, residency, and gatekeeper evidence.
- Legacy Step 8 pilot tests still pass (`7 passed`); the Step 10F strict gate is
  the authoritative launch input.

## 8. Sub-Step 10G — Launch Gate

- `core/readiness/launch_gate.py` and `scripts/launch_readiness.py`.
- Consumes 10A–10F artifacts plus the Rule 85 fix lane.
- Current result: **NOT_READY**, `63` blockers, `go_emitted: false`.
- Gate breakdown:
  - `10A` PASS
  - `10B` PASS
  - `10C` FAIL (soak below 7 days)
  - `10D` FAIL (0/12 evidence)
  - `10E` FAIL (6 drills not run)
  - `10F` FAIL (2/12 criteria)
  - `10B-FIX` FAIL (7 reviews/signatures pending)
- `docs/reports/LAUNCH_READINESS_REPORT.md` contains the blocker list and owner
  signature block.

## 9. Sub-Step 10H — Final Qualification

### Automated verification
```text
Step 10 suite:                 55 passed
Legacy targeted regression:    72 passed
Anti-bypass linter:            PASS
Anti-evasion linter:           PASS
Fix-lane structural check:     PASS except unsigned approvals/signatures
Branch CI (46224944447):       Integration PASS, Cross-step PASS, Fix lane FAIL (unsigned)
Launch gate:                   NOT_READY (63 blockers, no GO)
```

### Not verified
- Hosted 7-day soak.
- External pentest, accessibility, legal, privacy/DPIA, SOC 2, ISO 27001, and
  independent AI review.
- Signed pilot charter, gatekeepers, paging provider, key-recovery shares, and
  PITR restore drill.
- Real PG16/RLS, Temporal, OpenBao, Keycloak, and Playwright execution in this
  Termux environment; CI covers the Compose cell, but not native desktop control.

## 10. Owner Actions Before Any Launch Decision

1. Attach CI run `46224944447` to the handoff and re-run after signatures.
2. Obtain external OpenCode Appendix A review digests and owner signatures for
   `fix-001..fix-007`.
3. Run the hosted 7-day soak and attach the summary.
4. Supply all 12 external evidence rows with dates, owners, and references.
5. Run the six operations drills and attach evidence.
6. Complete the pilot charter, DPIA, security questionnaire, and gatekeeper
   signatures.
7. Re-run `scripts/launch_readiness.py`; only then may the owner decide
   `GO` or `NO-GO`. The repository never decides this automatically.

## 11. Verdict

**NOT_READY.** The code and automated gates are substantially built, but Step 10
is not qualified for launch. No production, pilot, or customer traffic should
be enabled from this state.
