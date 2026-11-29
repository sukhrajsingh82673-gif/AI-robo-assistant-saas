# Provider Outage Runbook

## Purpose
Handle outages of model, payment, email, storage, or identity providers without silent data loss or fabricated results.

## Detection
- Provider error rate, latency, and circuit-breaker state cross the alert threshold.
- A synthetic canary fails from at least two regions.
- The status page probe reports degraded or outage.

## Mitigation
1. Open the incident and name the provider, affected capabilities, and tenant scope.
2. Fail over to an approved secondary provider only if the data-processing terms cover it.
3. Queue idempotent work for retry; never mark a failed action successful.
4. Pause billing or metering for failed provider calls.
5. Update the status page with facts, not estimated recovery promises.

## Customer communication
Use the approved incident templates. State what is unavailable, what is safe, and when the next update will be published.

## Recovery
Replay queued work with idempotency keys, reconcile provider receipts, and verify ledger totals before closing the incident.

## Evidence
Attach provider status links, canary output, affected action ids, customer notice, and reconciliation report.
