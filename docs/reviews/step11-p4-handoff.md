# Step 11 Phase 4 Handoff Summary (§8A–§8D: Skills, Templates, MCP 2026-07-28, Connectors & External Agent Port)

- **Branch / Base Commit:** `step11-operational-autonomy` (building cleanly on `b8529dd`)
- **Date:** 2026-12-02
- **Reviewer Audit Verdict:** `PASS` (`b6744188-09de-460d-901f-d7ce77019b37`, after remediating `fe52fb31`)
- **Rule 85 Fix Requests:** `security/fix_requests/fix-016.md`, `security/fix_requests/fix-017.md`

## 1. What Was Built & Verified
1. **§8A Open Agent Skills & Security Sandbox (`core/operating_skills.py`, `.agents/skills/`, `core/agent_import/`):**
   - `AgentSkillRegistry(tenant_id, company_id)` maps builtin `SKILLS_CATALOG` SOPs into `agent_skills` and imports `.agents/skills/` (10 Apache-2.0 skills from `anthropics/skills`: `docx`, `pdf`, `pptx`, `xlsx`, `mcp-builder`, `skill-creator`, `webapp-testing`, `frontend-design`, `internal-comms`, `claude-api`, documented in `THIRD_PARTY_LICENSES.md` Section 4B).
   - `LicenseGate` enforces folder/frontmatter license detection (`LicenseViolationError` on unlicensed folders); `SkillImportScanner` inspects ClamAV `ProviderResult.metadata` verdicts (`INFECTED` / `PortStatus.FAILED` fail closed) and AST calls (excluding read-only `platform.system()`); `SandboxSkillRunner.run_skill_script` runs `.py`/`.js` helpers in isolated scratch CWDs with `RLIMIT_DATA` (Android/ARM64 Bionic CFI safe), `os.setsid()`, and scrubbed env without mutating parent `os.environ`.
   - `load_skill_for_execution` verifies recursive directory SHA-256 checksums (`SkillTamperedError` if tampered or missing) and grants `granted_authority = "NONE"`.
2. **§8B Curated MIT Templates (`agent_factory/templates/`, `agent_factory/spec/validator.py`, `agent_factory/roles/requirement_analyst.py`):**
   - Added 6 MIT starter YAML templates (`sales_executive.yaml`, `hr_people_ops.yaml`, `customer_support.yaml`, `operations_manager.yaml`, `accounting_controller.yaml`, `research_analyst.yaml`), dynamic `RequirementAnalyst` matching, `map_agency_agent_markdown()` G01 mapping, `TemplateLoader.sync_to_db(conn)` to `af_template`/`af_template_version`, `SpecValidator.known_tools` validation, and `ZonataRuntimeAdapter` `db_conn_factory` + `ZonataApprovalAdapter` Rule 15 enforcement.
3. **§8C MCP `2026-07-28`, Self-Service Connectors & Honest Adapters (`core/mcp_interoperability_runtime.py`, `core/automation_fabric/connector_registry.py`, `core/connectors.py`, `core/llm_runtime.py`):**
   - `MCPGateway` unified with `GovernedMCPClient` schema pinning (`discover_and_pin_tools`, fail-closed live `tools/list` verification across `STREAMABLE_HTTP` and `STDIO` raising `SchemaTamperingError`), normative `MCP-Protocol-Version: 2026-07-28`, `OriginBoundSecretVault` JIT tokens (removed `"opaque_token_val"` and unpinned auto-registration), `KillSwitchMatrix` sync, and real `ZonataMcpServer` tool/task dispatch + `DELETE /mcp`.
   - `GovernedConnectorRegistry` OpenAPI read-only discovery + human `OWNER`/`ADMIN` credential handoff via `connector_handoff_sessions` & `OriginBoundSecretVault` (`auto_created_account: False`, `tos_accepted: False`), plus honest `PortStatus.NOT_CONFIGURED` probes for `twenty_crm`, `chatwoot`, `erpnext`, `openai_dots`, and `grok`, and OpenAI/xAI entries in `llm_runtime.status()`.
4. **§8D External Agent Port, A2A v1.0 & Standard Webhooks (`core/a2a_interoperability_runtime.py`, `core/approvals.py`, `core/webhooks/standard_webhooks.py`, `web/integrations_workspace.js`, `api_server.py`):**
   - Signed A2A v1.0 Agent Cards served pre-SPA on `GET /.well-known/agent-card.json` and `GET /.well-known/agent.json`; `EXTERNAL_AGENT` non-employee isolation, Rule 15 approval block, cumulative budget caps, data-class enforcement, `<<<EXTERNAL_AGENT_OUTPUT>>>` delimiters, and DB-backed HMAC Standard Webhooks (`emit_mcp_event`, signed `/api/mcp/events/callback`).
   - Eliminated hardcoded fake UI toasts/metrics and `onclick` XSS vectors in `web/integrations_workspace.js`.
   - `migrations/{common,pg}/0041_step11_p4_skills_mcp_a2a.{sql,down.sql}` adds 4 multi-tenant tables (`FORCE ROW LEVEL SECURITY` in PG16) and aligns `pg/0030` & `pg/0033` policies to `zonata.tenant_id` + `company_id`.

## 2. Verification Results
- Phase 4 + regression suites (`pytest tests/test_step11_p4_skills_connectors_a2a.py tests/test_step4_governed_mcp.py tests/agent_factory/ tests/test_step3_agent_import.py tests/test_a2a*.py tests/test_mcp*.py tests/test_step9d_public_api.py -q`): **198 passed in 47.42s**.
- Security linters (`anti_bypass_linter.py` & `anti_evasion_linter.py`): **PASS**.
- Preservation suites & baseline sealing recorded after final edits below.
