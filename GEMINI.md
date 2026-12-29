# RoboAssistant Company OS & Development Guidelines

## Project Execution & Local Server
- The unified multi-tenant backend API and frontend web application are served via `api_server.py`.
- **Start Command**: `python3 api_server.py 8080`
- **Local URL**: `http://localhost:8080`
- **Health Check**: `http://localhost:8080/health`
- **Web UI**: `http://localhost:8080/` (serves `web/index.html`)

## Mandatory Git Workflow (Branch + PR + Independent Review)
- **Never push directly to `main` and never merge pull requests.**
- For every development task, bug fix, feature addition, or configuration update:
  1. Create a dedicated feature branch from `main` (one small PR per item).
  2. Audit existing code first (`file:line`), plan small PRs, and implement one PR at a time.
  3. Test and verify changes locally (including `http://localhost:8080/readyz` when running the server) and label evidence honestly as `LOCAL`, `MOCKED`, `SANDBOX`, `STAGING`, `PILOT`, or `PRODUCTION`.
  4. Stage modified and newly created files (`git add <files>`).
  5. Commit with a concise Conventional Commits message (`git commit -m "<type>: <description>"`).
  6. Push the **feature branch** (`git push -u origin <branch>`) and open a Pull Request against `main`.
  7. Wait for independent **OpenCode review** (`PASS` / `FAIL`). On `FAIL`, fix findings on the branch (maximum 3 rounds, then stop and escalate).
  8. Only the **human owner** merges approved PRs into `main`.

## Non-Negotiable Safety & Truth Rules
- **Protected files:** Never edit `security/OWNER_BETA_ATTESTATION.md`, never fabricate approvals or signatures, never delete history/evidence/tests, and never weaken checks to pass CI. Preserve voided automated signature records as-is.
- **Truthfulness:** Report unbuilt capabilities as `NOT_IMPLEMENTED` and missing credentials as `NOT_CONFIGURED`. Never return empty success, fixtures, or simulations as live results.
- **Secrets:** Never commit or log secrets, tokens, or DSNs in code, logs, prompts, screenshots, or evidence.
- **Governance:** Every side effect must pass through `AuthorityGateway` / `ActionGateway`, policy, approval, evidence, and kill switch at execution time.
