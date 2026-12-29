# ZONATA — Security and Authority Gaps (Step 0)

1. **Duplicate Vault & Credential Paths (`HIGH`):** Four vault modules (`core/secret_vault.py`, `core/vault/vault.py`, `core/vault_client.py`, `core/benchmarks/vault.py`) increase risk of inconsistent tenant scoping, rotation, and audit logging. Consolidate in Steps 1 & 3.
2. **Side-Effect Gate Verification (`HIGH`):** `core/action_gateway.py` and `core/policy_engine_v2.py` exist, but there is no CI AST/import check yet proving zero outbound side effects bypass `ActionGateway` / `AuthorityGateway`, approval, evidence, and kill switch. Planned for Step 2.
3. **Kill Switch Full-Scope Drill (`HIGH`):** `core/killswitch_matrix.py` needs end-to-end tests proving all 10 scopes (platform, tenant, employee, agent, integration, model provider, browser/terminal, finance, external communication, mission) halt new and active work with the AI down. Planned for Step 2.
4. **Prompt Injection Defense (`HIGH`):** Untrusted web/email/PDF/MCP/agent outputs require enforced instruction/data boundary tests and adversarial CI corpus. Planned for Step 3.
5. **Supply Chain / Dependabot (`HIGH`):** `git push` reported **4 GitHub Dependabot vulnerabilities on `main` (1 critical, 2 high, 1 moderate)**. Triage, update/pin, and verify SBOM in Step 3.
6. **Unsigned Protected-File Fix Requests (`GOVERNANCE`):** `security/fix_requests/TRACKER.md` tracks `38` strictly signed and `50` pending external OpenCode review + owner signature (including intentionally unsigned `fix-087` and `fix-088`). Never forge approvals or signatures.
7. **Protected Files Verified Untouched:** `security/OWNER_BETA_ATTESTATION.md` (1,489 bytes) and historical voided automated signature records were not edited.
8. **Wave-1 Connector Empty-Success Risk (`MEDIUM-HIGH`):** `core/connectors/wave1/*.py` return `{}` in live mode after `verify_live_configured()` instead of raising `NOT_IMPLEMENTED` or executing verified provider calls. Fix in Step 13.
9. **Identity & Authorization Model (`MEDIUM`):** Unify Keycloak/OpenFGA target decision with real cost report before adding extra servers. Planned for Step 3.
10. **Indirect Cross-Tenant Isolation (`HIGH`):** Live attack tests needed across search, object storage, vector memory, queues, logs, metrics, and exports in addition to PG16 RLS. Planned for Step 3.
