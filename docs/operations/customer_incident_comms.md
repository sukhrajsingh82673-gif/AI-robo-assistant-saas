# Customer Incident Communications Runbook

## Purpose
Publish accurate, approved incident updates without exposing tenant data or speculative root cause.

## Triggers
- Customer-visible outage, degraded capability, security incident, or data-integrity event.
- A status page incident is opened at SEV-1 or SEV-2.

## Channels
- Status page is the source of truth.
- Email and in-app notices are used for affected tenants.
- Regulated customers receive the contractually required channel.

## Templates
Use the approved templates in `docs/pilot/INCIDENT_COMMS.md`. Include impact, affected capabilities, start time, mitigations, and next update time.

## Approval
The incident commander approves technical facts. Legal counsel and the DPO approve security, privacy, and regulatory statements. No employee may promise a recovery time without approval.

## Evidence
Attach the published notices, approval record, affected tenant list, and timestamps.
