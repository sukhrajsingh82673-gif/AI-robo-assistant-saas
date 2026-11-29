# Queue Drain Runbook

## Purpose
Drain in-flight actions and Temporal/NATS queues safely before maintenance, rollback, or regional failover.

## Preconditions
- The change window and maximum drain time are approved.
- Producers are paused or new work is routed to a holding queue.
- Workers have a graceful shutdown path and lease expiry is understood.

## Drain
1. Stop accepting new missions at the gateway.
2. Signal workers to stop claiming new actions.
3. Wait for active leases to settle; do not delete unexpired leases.
4. Move retryable messages to the holding queue with their original idempotency keys.
5. Record every queue depth and the final message sequence.

## Verification
- Queue depth reaches zero or the approved holding state.
- No action remains `ASSIGNED` beyond its lease.
- Duplicate replay of a sampled message is a no-op.
- Resume smoke test completes without duplicate ledger entries.

## Resume
Restart workers, restore producers, and replay the holding queue in idempotency-key order.

## Evidence
Attach queue-depth snapshots, action ids, lease audit, replay result, and operator/timestamp.
