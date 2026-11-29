# Pilot Toolkit

## Purpose
Run a bounded, evidence-backed pilot without granting the platform autonomous go-live authority.

## Required artefacts
- `PILOT_CHARTER_TEMPLATE.md` signed by the executive sponsor and DPO.
- `PILOT_TERMS.md` reviewed by legal counsel.
- `DPIA_PILOT_TEMPLATE.md` completed by the DPO.
- `SECURITY_QUESTIONNAIRE.md` answers approved by the security lead.
- `SUPPORT_RUNBOOK.md` and `INCIDENT_COMMS.md` approved by support and legal.
- `EXIT_PLAN.md` tested with the customer.
- `PILOT_EVIDENCE_PACK.md` index with links to real evidence.

## Operating rules
1. Shadow mode starts with zero external writes.
2. The kill switch is tested before the first live mission.
3. No fabricated data, approvals, or audit evidence.
4. Every incident has an owner, timestamp, and customer communication.
5. The pilot ends with export, erasure receipt, and a written lessons record.

## Exit criteria
All twelve Step 10F criteria pass from artefacts, not from booleans in code. The gate may return `READY_FOR_HUMAN_GO_DECISION`; it never returns `GO`.
