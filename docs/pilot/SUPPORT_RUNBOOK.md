# Pilot Support Runbook

## Channels
- P1: paging provider and dedicated incident bridge.
- P2: support queue with a four-business-hour response target.
- P3: normal support queue.

## Intake
Record tenant, company, user, capability, mission id, timestamps, and whether external writes occurred.

## Triage
1. Confirm tenant and authority scope.
2. Check the status page and recent deploys.
3. Reproduce in shadow mode first.
4. Escalate security, privacy, or data-loss signals immediately.

## Resolution
Use the fix lane for protected code. Never patch production without a tested change. Record the root cause, customer impact, and follow-up owner.

## Evidence
Attach ticket id, timeline, logs, customer updates, and resolution approval.
