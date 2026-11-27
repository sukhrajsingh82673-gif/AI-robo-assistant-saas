# Security Posture

**Status:** Restricted production pilot — GO  
**Public GA:** NO-GO pending owner actions tracked in
[`docs/reports/RELEASE_BLOCKER_LEDGER.md`](../reports/RELEASE_BLOCKER_LEDGER.md)  
**Scope:** Repository, CI/CD, application controls, and GitHub settings

This document is the single entry point for the repository's security posture. It separates
controls that are enforced in code and CI from settings that must be enabled in the GitHub
repository by an owner.

---

## 1. Security control matrix

| Control area | Implemented control | Enforcement |
|---|---|---|
| Vulnerability disclosure | Private GitHub Security Advisories; no public security issues | [`SECURITY.md`](../../SECURITY.md) |
| Tenant isolation | Application tenant scoping plus PostgreSQL RLS policies and audit tests | `core/`, `migrations/pg/`, `tests/` |
| Identity and authority | RBAC, dual-control ownership, no self-granted authority, time-boxed support grants | `core/identity/`, `core/authority/` |
| Secrets | AES-256-GCM vault, gitleaks scan, placeholder-only examples | `core/secret_vault.py`, CI |
| Supply chain | Pinned container images, CycloneDX SBOM, pip-audit, licence allow-list, Dependabot | CI, `.github/dependabot.yml` |
| Static analysis | CodeQL for Python and JavaScript/TypeScript | `.github/workflows/codeql.yml` |
| Code review | CODEOWNERS and required PR checklist | `.github/CODEOWNERS`, PR template |
| Dependency review | High/critical dependency changes blocked on pull requests | `.github/workflows/dependency-review.yml` |
| OpenSSF posture | Weekly Scorecard analysis and SARIF upload | `.github/workflows/scorecard.yml` |
| Preservation | Cryptographic baselines for Steps 1–8 and protected-path policy | `docs/baselines/`, `security/protected_paths.yaml` |
| Evidence | SHA-256 chained billing ledger and Merkle evidence ledger | `core/billing/metering.py`, `core/evidence_service.py` |
| Incident response | 24-hour early warning and 72-hour CRA reporting runbook | [`CRA_INCIDENT_RUNBOOK.md`](CRA_INCIDENT_RUNBOOK.md) |

---

## 2. Required GitHub repository settings

These settings cannot be committed as files. An owner must enable them in
**Settings → Security** and **Settings → Branches**.

- [ ] Enable **Private vulnerability reporting**.
- [ ] Enable **Dependabot alerts** and **Dependabot security updates**.
- [ ] Enable **Secret scanning** and **Push protection**.
- [ ] Enable **CodeQL** default setup or keep the committed CodeQL workflow.
- [ ] Protect `main`: require pull request, CODEOWNERS review, passing CI, and conversation
      resolution before merge.
- [ ] Require signed commits on `main`.
- [ ] Restrict force pushes and branch deletion on `main`.
- [ ] Require two-factor authentication for all maintainers.
- [ ] Restrict GitHub Actions to selected actions and require approval for first-time contributors.
- [ ] Create protected `staging` and `production` environments with required reviewers.

---

## 3. CI security gates

The following gates run on pull requests and pushes to `main`:

1. `gitleaks` secret detection.
2. Python bytecode compilation and JavaScript syntax checks.
3. AST anti-evasion and anti-bypass linters.
4. `pip-audit` dependency vulnerability scan.
5. CycloneDX SBOM generation and artifact upload.
6. Dependency licence allow-list.
7. Preservation and git-diff integrity tests.
8. SQLite and PostgreSQL 16 qualification suites.
9. CodeQL static analysis.
10. Dependency review for dependency-changing pull requests.
11. OpenSSF Scorecard on a weekly schedule.

A pull request is not eligible for human merge approval unless every required check passes.

---

## 4. Known limitations

The repository reports these honestly rather than claiming live capability:

| Limitation | Current state |
|---|---|
| Browser automation | Runtime probe reports `NOT_IMPLEMENTED` in the sovereign core; tests use governed sandbox paths |
| Desktop control | Runtime probe reports `NOT_IMPLEMENTED`; no live GUI backend in the test environment |
| PostgreSQL RLS | Policies and tests exist; the staging capability probe reports `rls_active: false` until the production database role is configured |
| Live LLM providers | Sandbox/test mode by default; production keys are deployment-owner supplied |
| Payments and billing | Sandbox adapters verified; live Stripe/Razorpay secrets are owner-supplied |
| Public GA | Blocked by five owner actions in the release blocker ledger |

---

## 5. Reporting a vulnerability

Do not open a public issue. Use GitHub Private Vulnerability Reporting or the contact path in
[`SECURITY.md`](../../SECURITY.md). Include affected component, reproduction steps with synthetic
data only, and impact on tenant isolation, authority, secrets, or sandbox containment.
