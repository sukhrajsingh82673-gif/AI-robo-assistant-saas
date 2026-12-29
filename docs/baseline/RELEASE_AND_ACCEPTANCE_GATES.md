# ZONATA — Release and Acceptance Gates (G0–G13)

No gate may pass on `LOCAL` or `MOCKED` evidence alone (Step 20 rule). Evidence levels: `LOCAL` | `MOCKED` | `SANDBOX` | `STAGING` | `PILOT` | `PRODUCTION`.

| Gate | Name | Current Status | Blocking Evidence Required |
|---|---|---|---|
| `G0` | Baseline | `IN_PROGRESS` | PRs #75/#76/#77 merged by owner; live staging `/readyz` returns `200 READY` |
| `G1` | Governance | `NOT_PASSED` | Step 2: Constitution, PolicyEngine, AuthorityGateway, ApprovalEngine, EvidenceLedger, 10-scope kill switch, CI side-effect gate |
| `G2` | Execution | `NOT_PASSED` | Step 6: Sandboxed co-worker spec mission surviving restarts with host/egress block proofs |
| `G3` | Durability | `NOT_PASSED` | Step 4: Paid hosting, Temporal/DBOS ADR + owner decision, real LangGraph PG checkpointer, 5-point worker-kill + multi-day approval wait test |
| `G4` | Workforce | `NOT_PASSED` | Step 9: AI CEO assigns/monitors real missions across two departments; every report number traces to records |
| `G5` | Factory | `NOT_PASSED` | Step 8: Single canonical factory + real Google ADK teams + full cert/revoke/rollback lifecycle |
| `G6` | Gateway | `NOT_PASSED` | Step 5: Two real providers complete same task; blocked provider blocked; restricted data never leaks; rollback verified |
| `G7` | Onboarding | `NOT_PASSED` | Step 10: Company-from-zero interview, blueprint approval, provisioning catalogue, zero unauthorized purchase/publish |
| `G8` | Industry | `NOT_PASSED` | Step 16: Hospitality to T3, then healthcare; core behaves identically with packs removed |
| `G9` | Hybrid | `NOT_PASSED` | Step 17: Reference customer deployment + control-link disconnect/resume test |
| `G10` | Integration | `NOT_PASSED` | Step 13: Fix wave-1 `{}` shells; prove first 5 connectors in provider sandboxes with retry/revoke |
| `G11` | Security | `NOT_PASSED` | Step 3 + Step 20: Dependabot fixes, indirect cross-tenant attack suite, prompt injection CI set, independent human security assessment |
| `G12` | Evolution | `NOT_PASSED` | Step 19: Opportunity report, isolated eval, owner-approved adapter add + rollback |
| `G13` | Release | `NOT_PASSED` | Step 18 + Step 20: Tenant closure proof, golden missions regression gate, restore drill, design-partner pilot on M5 evidence |
