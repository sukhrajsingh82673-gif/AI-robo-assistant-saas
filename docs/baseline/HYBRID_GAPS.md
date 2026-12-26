# ZONATA — Hybrid Deployment Gaps (Step 0)

Product decision (unchanging): **hybrid deployment** with separated control, data, and execution planes.

## Current Assets

- `render.yaml`: Render free-tier web service (`plan: free`, `healthCheckPath: /readyz`), now annotated with free-tier 15-idle-minute sleep and no `preDeployCommand` limitations (PR #76).
- `Dockerfile`: single container image running `api_server.py` as UID `10001` (`--start-period=30s` after PR #76).
- `deploy/`: `compose/`, `free_tier/`, `scripts/`, `terraform/`.
- `k8s/`: `17` manifests (`00-namespace.yaml`..`16-edge-waf-gateway.yaml`).
- `core/edge/`, `core/residency/`: partial modules exist.

## Gaps to Close (Before Step 4 / In Step 17)

1. **Free-Tier Hosting Limits (`HIGH`):** Render's free web service sleeps after 15 idle minutes and may restart at any time. Paid hosting is required before Step 4 durability acceptance.
2. **Release-Step Separation (`MEDIUM`):** `scripts/integration_migrate.py` exists, and PR #76 adds `ZONATA_SKIP_STARTUP_MIGRATIONS=1` + bounded timeouts, but live Render/cloud paid-plan `preDeployCommand` is not yet configured.
3. **Plane Classification (`MEDIUM`):** Every service needs explicit classification across ZONATA cloud, customer-managed, customer-hosted with management link, external provider, and local/edge.
4. **Reference Customer Deployment (`NOT_IMPLEMENTED`):** No verified end-to-end reference bundle where customer owns DB, keys, secrets, and object storage with mTLS, tenant-bound identity, and local workers.
5. **Control-Link Disconnect Test (`NOT_IMPLEMENTED`):** Must prove that cutting the control link puts the customer plane into safe state (no fresh-auth actions executed, evidence preserved) and resumes cleanly on reconnect.
6. **Air-Gapped / Regional Cell Validation (`NOT_IMPLEMENTED`):** Verify backup/restore, upgrade, and rollback per cell in Step 17.
