# On-Call and Escalation

## Paging provider
The contracted paging provider is `UNASSIGNED`. Owner: SRE Lead. The provider contract and a tested page are required before launch.

## Severity matrix
| Severity | Response | Page |
| :--- | :--- | :--- |
| SEV-1 | Immediate | Primary + secondary + executive |
| SEV-2 | 15 minutes | Primary + secondary |
| SEV-3 | Next business day | Primary |

## Escalation
1. Primary on-call acknowledges within the target.
2. If unacknowledged, page the secondary.
3. For SEV-1, notify the incident commander, security lead, DPO, and executive sponsor.
4. Open the incident record and status page entry.

## Handoff
Record open incidents, current mitigations, next actions, and customer commitments. The outgoing and incoming on-call both acknowledge the handoff.

## Evidence
Attach the paging-provider test, rota snapshot, escalation timestamps, and handoff record.
