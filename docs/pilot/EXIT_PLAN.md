# Pilot Exit Plan

## Triggers
Pilot end date, customer request, security incident, or failure to meet exit criteria.

## Export
1. Freeze the tenant.
2. Export customer data and metadata in a self-contained format.
3. Generate a manifest with SHA-256 hashes.
4. Deliver through the approved secure channel.

## Erasure
1. Obtain the customer DPO's written erasure instruction.
2. Delete primary data, backups per policy, and derived artefacts.
3. Revoke credentials, keys, and integration grants.
4. Produce a cryptographic erasure receipt tied to the export manifest.

## Verification
Confirm export integrity, deletion across replicas, revoked access, and retained legal-hold exceptions.

## Evidence
Attach export manifest, erasure receipt, revocation log, operator, reviewer, and timestamps.
