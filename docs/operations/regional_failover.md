# Regional Failover Runbook

## Purpose
Move service from the primary region cell to the approved standby cell while preserving residency and tenant isolation.

## Preconditions
- The primary cell is unhealthy or the incident commander declares failover.
- The standby cell has current data, keys, and configuration.
- Customers in restricted regions have an approved routing decision.

## Failover
1. Freeze writes in the primary cell and record the last committed sequence.
2. Verify standby replication lag is within the approved RPO.
3. Promote the standby database and rotate the cell routing record.
4. Start API, worker, scheduler, and outbox drain in the standby cell.
5. Keep the old primary fenced to prevent split-brain writes.

## Verification
- `/readyz` passes in the standby cell.
- A synthetic mission completes and its ledger entry is visible.
- Residency probes confirm no cross-region customer data movement.
- Paging and status page reflect the new active cell.

## Failback
Failback is a separate change. Rebuild the old cell, replay from the active primary, and repeat verification before moving traffic.

## Evidence
Attach the routing change, replication lag, promotion logs, smoke mission id, and operator/timestamp record.
