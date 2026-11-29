# Key Compromise Runbook

## Purpose
Revoke and rotate compromised keys, including KMS, signing, provider, and recovery-share material.

## Detection
- Unexpected key use, impossible-travel access, provider alert, or leaked artifact.
- A recovery-share holder reports loss or coercion.

## Revocation
1. Disable the affected key version and revoke dependent sessions.
2. Preserve audit evidence before deleting any key material.
3. Rotate the key in the approved KMS/OpenBao path.
4. Re-encrypt affected secrets and reissue provider credentials.
5. Re-share recovery material only under the approved quorum.

## Rotation
Run the rotation job in staging first, then production. Verify old key versions cannot decrypt new data and new versions can.

## Customer impact
Assess whether customer data or signatures are affected. The DPO and legal counsel decide notification.

## Evidence
Attach key ids (never key material), rotation logs, revocation receipts, quorum attestation, and customer-impact assessment.
