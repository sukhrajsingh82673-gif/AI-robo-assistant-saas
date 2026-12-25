# Security Policy

For the control matrix, CI gates, known limitations, and GitHub settings checklist, see
[`docs/security/SECURITY_POSTURE.md`](docs/security/SECURITY_POSTURE.md).

## Supported Versions

ZONATA is currently in **pre-GA beta** with launch gate **`NOT_READY`**. Only the latest commit on the default branch (`main`) receives security fixes; there are no supported release branches or LTS tags yet.

| Version / Branch | Supported |
| :--- | :--- |
| `main` (latest commit) | Yes (best effort, pre-GA beta) |
| Older commits / feature branches / archived tags | No |

## Reporting a Vulnerability

**Do not report security vulnerabilities in public GitHub issues, pull requests, or discussions.**

Disclose suspected vulnerabilities privately to the repository owner via **GitHub Private Vulnerability Reporting (Security Advisories)** on this repository. Include:

- Affected module, endpoint, or dependency.
- Minimal reproduction steps using **synthetic data only**.
- Expected vs. actual behavior and impact on tenant isolation, authority boundaries, secret handling, or sandbox containment.

### Never Include Secrets in Reports or Issues

Never attach or paste API keys, tokens, passwords, signing keys, pairing codes, session cookies, `.env` files, or real customer/tenant data into GitHub issues, pull requests, comments, or advisory attachments. Use redacted placeholders or synthetic canaries only.

## Incident Response & Runbook

Triage and incident response procedures are documented in [`docs/security/CRA_INCIDENT_RUNBOOK.md`](docs/security/CRA_INCIDENT_RUNBOOK.md). Historical governance/security incident records are preserved under `security/incidents/`.

## Key Security Boundaries (Honest Scope)

- **Tenant isolation:** Application-level tenant scoping and PostgreSQL 16 Row-Level Security (RLS) are tested in CI; staging live verification remains tracked in [`docs/reports/PROVE_IT.md`](docs/reports/PROVE_IT.md).
- **Fail-closed configuration:** Runtime environment classification (`core/runtime_env.py`) treats unset, unknown, or conflicting `APP_ENV`/`ZONATA_ENV` values as non-dev, and secret vaults refuse ephemeral dev keys outside explicit dev environments.
- **Co-worker node confinement:** Browser URL policy and terminal flag allow-listing provide policy-level confinement (`PARTIAL`), not an OS/container sandbox.
- **Automated screening:** Commits and PRs are screened with `gitleaks`, CodeQL, Dependency Review, and AST policy linters (`scripts/anti_evasion_linter.py`, `scripts/anti_bypass_linter.py`).
