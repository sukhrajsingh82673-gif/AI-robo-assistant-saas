# Step 11 Phase 5 — The Company Runs Itself

Status: **IMPLEMENTED (library + persistence + tests)**. API/web wiring and live
external runs remain gated (see "Not done here").

## What was built (additive)

| Capability | Module | Persistence |
|---|---|---|
| Owner goal → persisted plan → execution → variance | `core/goals/engine.py` (`OwnerGoalEngine`) | `owner_goals`, `goal_plans`, `goal_tasks`, `goal_task_events`, `goal_variance_reports` |
| Idempotent payments (no duplicate side effects) | `core/goals/engine.py` (`PaymentGuard`) | `payment_intents` (unique idempotency + natural-key dedupe) |
| Autonomy ladder A0–A4 | `core/autonomy_ladder.py` (`AutonomyLadder`) | `autonomy_ladder_state`, `autonomy_ladder_events` (+ governor `ai_employee_autonomy_levels`) |
| Owner cockpit (cash, profit, forecast, risks, decisions) | `core/cockpit/service.py` (`OwnerCockpit`) | `owner_cockpit_snapshots` |
| Migration | `migrations/{common,pg}/0042_step11_p5_goal_engine_ladder_cockpit.sql` (+ `.down.sql`) | — |
| Acceptance suite | `tests/test_step11_p5_company_runs_itself.py` (4 tests) | — |

Runs use runtime DDL for SQLite (tests) and migration `0042` for PostgreSQL 16.

## Acceptance mapping

- **Goal → plan → execution → variance**: `test_01` creates a goal, persists a
  2-step plan, executes it to `COMPLETED`, and records a variance report
  (`actual 11,500` vs `target 10,000` → `+1,500 / +15%`, `MET`).
- **Three-company simulation**: `test_01` runs the same flow for three isolated
  `(tenant, company)` pairs and asserts each company only sees its own goal,
  tasks and single payment.
- **No duplicate payment**: `test_01` submits the same payment twice with the
  same idempotency key (→ `DUPLICATE_BLOCKED`) and again with a different key
  but the same natural key (→ `DUPLICATE_BLOCKED`); exactly one payment exists.
- **Missing evidence stops a workflow**: `test_02` blocks the plan at the first
  evidence-requiring task; the downstream task stays `PENDING` and the goal is
  `BLOCKED`.
- **Autonomy ladder**: `test_03` proves A0→A1→A2→A3 requires evidence + a human
  authorizer (self-elevation and skipped levels rejected), enforces the A3 $500
  spend ceiling, and demotes immediately to A1 on incident (4 audit events).
- **Owner cockpit**: `test_04` computes cash `12,000`, profit `12,000`,
  forecast `12,000` from ledger entries, surfaces the evidence-blocked task as a
  risk, lists the open goal as a decision, and is tenant/company-isolated.

## Verification

```
pytest tests/test_step11_p5_company_runs_itself.py      -> 4 passed
pytest tests/test_preservation_step10.py                -> 5 passed
```

## Not done here (owner / external gates)

- Phase 5 **web/API surface for the cockpit** is not wired into `api_server.py`
  (protected path → requires the signed fix lane or a dedicated additive router).
- A genuine **90-day real-time run** for three live companies is external; the
  three-company simulation above is accelerated and deterministic.
- Live queue/scheduler/email dispatch depends on Temporal/SMTP availability
  (`NOT_CONFIGURED` in this environment).
