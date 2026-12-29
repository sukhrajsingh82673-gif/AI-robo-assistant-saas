# Keycloak & OpenFGA Target Assessment (Step 3)

- **Status:** `NOT_DEPLOYED` (intended targets preserved; **no extra servers added**)
- **Current Real Implementation:** Built-in tenant-scoped auth (`core/auth.py`), `security/public_routes.json` allow-list (43 public routes), `PolicyEngineV2`, `AuthorityGateway` scoped grants (`core/authority/grants.py`), and PostgreSQL 16 forced RLS.
- **Why Not Added Yet:** Adding Keycloak + OpenFGA servers adds ~2 extra stateful services (memory, DB, upgrades, TLS, backups) and is incompatible with free-tier staging (`render.yaml:16`).
- **Estimated Hosting Cost When Needed:** ~$15–$50/month for small dedicated staging containers (or operator-hosted on customer VPC in hybrid deployments). Owner approval required before provisioning paid infrastructure.
- **Adapter Readiness:** Identity and authorization contracts live in `core/ports/identity.py` and `core/ports/authorization.py`, so Keycloak / OpenFGA can be plugged in behind adapters without rewriting the Kernel.
