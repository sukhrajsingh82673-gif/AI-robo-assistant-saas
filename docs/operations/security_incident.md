# Security Incident Runbook

## Purpose
Contain, investigate, and notify for suspected credential, tenant-isolation, or data-integrity incidents.

## Severity
- SEV-1: confirmed cross-tenant access, key compromise, or destructive data loss.
- SEV-2: credible attempted intrusion or control failure without confirmed data loss.
- SEV-3: policy violation or suspicious activity requiring investigation.

## Containment
1. Open a restricted incident channel and preserve logs.
2. Revoke affected sessions, tokens, and keys through the approved control plane.
3. Isolate the affected cell or tenant without destroying forensic evidence.
4. Engage the security lead, DPO, and legal counsel for notification decisions.

## Notification
Follow contractual and statutory deadlines. Do not speculate about scope. The DPO and legal counsel approve external notices.

## Forensics
Capture audit logs, host telemetry, database audit rows, and chain-of-custody hashes. Keep evidence in the restricted evidence store.

## Evidence
Attach the timeline, containment actions, forensic hashes, notification approvals, and post-incident review.
