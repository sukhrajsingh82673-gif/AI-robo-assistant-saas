# Step 6 Evaluation: Browser, Desktop, Orchestration & OAuth Email (2027-01-02)

## 1. Browser & Desktop Tools

| Tool | Latest Checked | Licence | Decision | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Playwright** | `1.66.0` (hash-locked in `requirements/browser.txt`, latest `1.66.1` available) | Apache-2.0 | **ADOPT (hash-locked with `greenlet==3.5.6` in `requirements/browser.txt`)** behind `BrowserPort` with context-level default-deny `ctx.route()` egress & SSRF guard and per-`(tenant_id, company_id)` contexts. | `REAL` when `playwright` installed; `SANDBOX` / `NOT_CONFIGURED` otherwise. Note: Chromium DNS rebinding requires `--host-resolver-rules` or IP-pinning proxy before enabling production external egress. |
| **Browser Use** | `1.0.12` | MIT | **DEFER (do not install in core image)**. Adds LLM-driven click loops that conflict with strict Step 6 policy-first routing unless wrapped behind `ActionGateway` per action. | `NOT_IMPLEMENTED` |
| **Stagehand** | `4.x` (TS); legacy `stagehand-py` deprecated | MIT | **REJECT Python path** (`stagehand-py` deprecated). | `NOT_IMPLEMENTED` |
| **Cua** | `pip install cua` (legacy `cua-agent`/`cua-computer`/`cua-core`/`cua-som` deprecated) | MIT (SDK/CLI/Driver); FSL-1.1-MIT (Spaces/Bench) | **DEFER**. Only adopt in an isolated snapshot/rollback VM when explicit desktop GUI automation is approved by owner. | `NOT_IMPLEMENTED` |

## 2. Orchestration & `orjson` CVE Hold

- **`orjson` (`<= 3.13.0`)**: **NO upstream fixed release** as of 2027-01-02 (5 disclosed CVEs: `CVE-2026-111182`, `CVE-2026-120505`, `CVE-2026-120506`, `CVE-2026-111186`, `CVE-2026-111189`).
- **Decision**: Do **NOT** install `langgraph`, `langgraph-checkpoint-postgres`, or `orjson` in the production image until an upstream fix exists or owner approves a reviewed replacement/fork.
- **DBOS**: Active durable workflow engine on PostgreSQL 16 (MIT).
- **Google ADK (`2.0` series, Apache-2.0)**: Deferred behind explicit opt-in; never silently faked.

## 3. OAuth-First Business Email & Owner Boundaries

- **Google Workspace (Gmail API)** and **Microsoft 365 (Graph API)**: OAuth-first interfaces only; **never request raw passwords**. Currently marked **`NOT_CONFIGURED`** until tenant OAuth client credentials & consent tokens are provisioned in the Vault.
- **Owner-only actions (never bypassed or automated)**: CAPTCHA / anti-bot challenges, government ID / phone verification, payment method entry, legal terms acceptance.
