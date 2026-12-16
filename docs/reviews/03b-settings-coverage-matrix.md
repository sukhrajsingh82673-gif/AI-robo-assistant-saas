# Prompt 03b Settings Control Centre — Coverage Matrix

- **Total settings:** 330
- **Enforced:** 159
- **Saved but not applied yet (`NOT_APPLIED`):** 159 (ratchet ceiling: `159`)
- **Action:** 2
- **Hidden:** 4
- **Locked by platform:** 6
- **Broken symbols:** 0

## Unapplied Settings Queued by Target Prompt
- **Prompt 04:** 24 settings
- **Prompt 05:** 23 settings
- **Prompt 06:** 112 settings

## Complete 330-Setting Registry Matrix

| Key | Section | Category | Status | Enforcer / Target Prompt |
|---|---|---|---|---|
| `acc_display_name` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_email` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_timezone` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_secondary_timezones` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_density` | `general_organization` | `account` | `ENFORCED` | web/ura_settings.js:apply |
| `host_emergency_stop` | `security_compliance` | `host` | `ENFORCED` | core/executive_decision.py; core/spend_governor.py; core/agent_factory_runtime.py; core/browser_use_execution_runtime.py; api_server.py:RoboAssistantRequestHandler |
| `host_authority_scope` | `security_compliance` | `host` | `HIDDEN` | HIDDEN |
| `host_killswitch_finances` | `security_compliance` | `host` | `ENFORCED` | core/spend_governor.py:SpendGovernor.evaluate_spend |
| `host_killswitch_desktop` | `security_compliance` | `host` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `comp_legal_name` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_industry` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_business_model` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_base_currency` | `companies` | `company` | `ENFORCED` | core/company_setup/service.py:CompanySetupService.preferences |
| `comp_operating_entities` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_operating_timezones` | `companies` | `company` | `ENFORCED` | core/company_setup/service.py:CompanySetupService.preferences |
| `company_delete_recovery_days` | `companies` | `company` | `ENFORCED` | core/company_setup/service.py:CompanySetupService._recovery_days |
| `org_hierarchy_enforcement` | `general_organization` | `organization` | `NOT_APPLIED` | Prompt 06: Awaiting full org hierarchy & delegation graph enforcement. |
| `org_max_exec_span` | `general_organization` | `organization` | `NOT_APPLIED` | Prompt 06: Awaiting full org hierarchy & delegation graph enforcement. |
| `rbac_default_role` | `team_access` | `users` | `NOT_APPLIED` | Prompt 06: Awaiting team provisioning, WebAuthn passkeys & concurrent session caps. |
| `rbac_two_person_rule` | `team_access` | `users` | `ENFORCED` | core/settings/approvals.py:SettingsApprovals.decide |
| `ai_master_enablement` | `ai_agents_employees` | `ai` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_reasoning_depth` | `ai_agents_employees` | `ai` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_prompt_injection_guard` | `ai_agents_employees` | `ai` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_primary_provider` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_provider` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_model` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_base_url` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_api_key` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_temperature` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_max_tokens` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_timeout_seconds` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_gemini_api_token` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_circuit_breaker_retries` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ceo_autonomy_level` | `ai_agents_employees` | `ai_ceo` | `ENFORCED` | core/executive_decision.py:ExecutiveDecisionEngine |
| `ceo_spending_limit` | `ai_agents_employees` | `ai_ceo` | `ENFORCED` | core/executive_decision.py:ExecutiveDecisionEngine |
| `ceo_council_enabled` | `ai_agents_employees` | `ai_ceo` | `NOT_APPLIED` | Prompt 04: Awaiting autonomous AI CEO continuous cognition loop & executive council runtime. |
| `ceo_continuous_cognition_mins` | `ai_agents_employees` | `ai_ceo` | `NOT_APPLIED` | Prompt 04: Awaiting autonomous AI CEO continuous cognition loop & executive council runtime. |
| `assistant_show_button` | `ai_agents_employees` | `assistant` | `ENFORCED` | web/ura_assistant.js:applyAssistantSettings |
| `assistant_open_as` | `ai_agents_employees` | `assistant` | `ENFORCED` | web/ura_assistant.js:applyAssistantSettings |
| `assistant_default_scope` | `ai_agents_employees` | `assistant` | `ENFORCED` | web/ura_assistant.js:applyAssistantSettings |
| `assistant_confirmations` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_service.py:URAAssistantService.stream |
| `assistant_remember_conversations` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_service.py:URAAssistantService.stream |
| `assistant_background_work` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_service.py:URAAssistantService.create_job |
| `assistant_meetings_enabled` | `ai_agents_employees` | `assistant` | `ENFORCED` | api_server.py:_ura_meeting_access |
| `assistant_web_access` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_web.py:load_web_access |
| `assistant_web_allowlist` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_web.py:load_web_access |
| `assistant_web_blocklist` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_web.py:load_web_access |
| `assistant_meeting_recording_notice` | `ai_agents_employees` | `assistant` | `ENFORCED` | core/ura_assistant_meetings.py:recording_notice |
| `wf_max_concurrent_agents` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/agent_factory_runtime.py:GovernedAgentFactory |
| `wf_autonomous_spawning` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/agent_factory_runtime.py:GovernedAgentFactory |
| `af_mandatory_simulation` | `ai_agents_employees` | `agent_factory` | `NOT_APPLIED` | Prompt 04: Awaiting Agent Factory simulation gate integration. |
| `mission_outcome_verification` | `ai_agents_employees` | `missions` | `NOT_APPLIED` | Prompt 04: Awaiting mission orchestrator outcome verifier integration. |
| `mission_retry_limit` | `ai_agents_employees` | `missions` | `NOT_APPLIED` | Prompt 04: Awaiting mission orchestrator outcome verifier integration. |
| `wf_durable_checkpointing` | `ai_agents_employees` | `workflows` | `NOT_APPLIED` | Prompt 04: Awaiting durable Temporal workflow setting bindings. |
| `tools_sandboxed_exec` | `ai_agents_employees` | `tools` | `NOT_APPLIED` | Prompt 05: Awaiting governed tool sandbox & egress controller. |
| `tools_authority_ceiling` | `ai_agents_employees` | `tools` | `NOT_APPLIED` | Prompt 05: Awaiting governed tool sandbox & egress controller. |
| `mcp_allow_external_servers` | `integrations` | `mcp` | `NOT_APPLIED` | Prompt 06: Awaiting external MCP registry TLS & server pooling. |
| `a2a_inter_agent_auth` | `ai_agents_employees` | `a2a` | `NOT_APPLIED` | Prompt 04: Awaiting cross-agent A2A protocol & discovery wiring. |
| `desk_enable_control` | `browser_automation` | `desktop` | `NOT_APPLIED` | Prompt 05: Awaiting desktop robot automation node integration. |
| `desk_fps_limit` | `browser_automation` | `desktop` | `NOT_APPLIED` | Prompt 05: Awaiting desktop robot automation node integration. |
| `browser_headless_mode` | `browser_automation` | `browser` | `NOT_APPLIED` | Prompt 05: Awaiting governed headless browser worker policy integration. |
| `browser_ssrf_protection` | `browser_automation` | `browser` | `NOT_APPLIED` | Prompt 05: Awaiting governed headless browser worker policy integration. |
| `term_execution_enabled` | `browser_automation` | `terminal` | `ENFORCED` | api_server.py:POST /api/terminal/execute |
| `term_max_lease_seconds` | `browser_automation` | `terminal` | `ENFORCED` | api_server.py:POST /api/terminal/execute |
| `openhands_repo_sandbox` | `browser_automation` | `openhands` | `NOT_APPLIED` | Prompt 05: Awaiting OpenHands sandboxing node wiring. |
| `integ_least_privilege` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `data_retention_days` | `data_storage_backups` | `data` | `NOT_APPLIED` | Prompt 06: Awaiting semantic indexing & DLP pipeline policy bindings. |
| `files_max_upload_mb` | `data_storage_backups` | `files` | `ENFORCED` | core/records_workspace.py:_effective_upload_limit_bytes |
| `records_deduplication` | `data_storage_backups` | `records` | `NOT_APPLIED` | Prompt 06: Awaiting automated records deduplication & default folder routing. |
| `fin_accounting_method` | `spending_budgets` | `finance` | `NOT_APPLIED` | Prompt 06: Awaiting ERP accounting close & receipt reconciliation. |
| `fin_high_expense_approval` | `spending_budgets` | `finance` | `ENFORCED` | core/executive_decision.py:ExecutiveDecisionEngine; core/enterprise_finance.py |
| `comm_smtp_server` | `notifications` | `communication` | `ENFORCED` | core/company_setup/email_adapter.py:ExportEmailAdapter.send |
| `comm_smtp_port` | `notifications` | `communication` | `ENFORCED` | core/company_setup/email_adapter.py:ExportEmailAdapter.send |
| `comm_sender_identity` | `notifications` | `communication` | `ENFORCED` | core/company_setup/email_adapter.py:ExportEmailAdapter.send |
| `comm_dispatch_rate_limit` | `notifications` | `communication` | `NOT_APPLIED` | Prompt 06: Awaiting org-wide dispatch rate-limiting gateway. |
| `comm_tls_enforced` | `notifications` | `communication` | `ENFORCED` | core/company_setup/email_adapter.py:ExportEmailAdapter.send |
| `notify_critical_sms` | `notifications` | `notifications` | `NOT_APPLIED` | Prompt 06: Awaiting SMS escalation & digest notification worker. |
| `notify_in_app_toast` | `notifications` | `notifications` | `NOT_APPLIED` | Prompt 06: Awaiting SMS escalation & digest notification worker. |
| `notify_severity_threshold` | `notifications` | `notifications` | `NOT_APPLIED` | Prompt 06: Awaiting SMS escalation & digest notification worker. |
| `notify_digest_interval` | `notifications` | `notifications` | `NOT_APPLIED` | Prompt 06: Awaiting SMS escalation & digest notification worker. |
| `notify_escalation_sms_number` | `notifications` | `notifications` | `NOT_APPLIED` | Prompt 06: Awaiting SMS escalation & digest notification worker. |
| `appr_auto_escalation_hours` | `team_access` | `approvals` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled auto-escalation worker. |
| `gov_kill_switch_active` | `security_compliance` | `governance` | `ENFORCED` | core/browser_use_execution_runtime.py:BrowserKillSwitch.is_killed |
| `priv_pii_masking` | `security_compliance` | `privacy` | `NOT_APPLIED` | Prompt 06: Awaiting automated DSAR & SIEM export anonymization pipeline. |
| `comp_regulatory_profile` | `security_compliance` | `compliance` | `NOT_APPLIED` | Prompt 06: Awaiting compliance profile rule packs. |
| `audit_ledger_hashing` | `audit_activity` | `audit` | `HIDDEN` | HIDDEN |
| `audit_immutability_mode` | `audit_activity` | `audit` | `HIDDEN` | HIDDEN |
| `sec_require_mfa` | `security_compliance` | `security` | `ENFORCED` | core/company_setup/service.py:CompanySetupService._mfa_required |
| `sec_session_duration_hours` | `security_compliance` | `security` | `NOT_APPLIED` | Prompt 06: Awaiting hardware passkey, device trust & IP allowlist middleware. |
| `sec_device_trust` | `security_compliance` | `security` | `NOT_APPLIED` | Prompt 06: Awaiting hardware passkey, device trust & IP allowlist middleware. |
| `cost_global_budget_monthly` | `spending_budgets` | `usage` | `ENFORCED` | core/spend_governor.py:SpendGovernor.evaluate_spend |
| `cost_alert_threshold_pct` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `bill_plan_tier` | `billing_plan` | `billing` | `HIDDEN` | HIDDEN |
| `api_rate_limit_rpm` | `integrations` | `api` | `NOT_APPLIED` | Prompt 06: Awaiting custom developer key vault & per-tenant CORS/IP rules. |
| `webhook_verify_signatures` | `integrations` | `webhooks` | `NOT_APPLIED` | Prompt 06: Awaiting outbound webhook retry & signing configuration bindings. |
| `loc_date_format` | `general_organization` | `localization` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `loc_reporting_timezone` | `general_organization` | `localization` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `loc_operating_timezones` | `general_organization` | `localization` | `NOT_APPLIED` | Prompt 06: Awaiting regional workspace scheduling & multi-timezone rules. |
| `app_theme` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `app_high_contrast` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `rec_auto_snapshot_frequency` | `data_storage_backups` | `recovery` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled off-host backup replication & DR drills. |
| `mon_health_probe_interval_s` | `infrastructure_stack` | `monitoring` | `NOT_APPLIED` | Prompt 06: Awaiting observability probes & circuit-breaker telemetry exporters. |
| `ent_scim_provisioning` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `flag_hal_multimodal` | `infrastructure_stack` | `features` | `NOT_APPLIED` | Prompt 05: Awaiting HAL multimodal worker rollout. |
| `adv_debug_logging` | `advanced_danger` | `advanced` | `NOT_APPLIED` | Prompt 06: Awaiting kernel cache & quarantine runtime controls. |
| `diag_wal_auto_checkpoint` | `infrastructure_stack` | `diagnostics` | `NOT_APPLIED` | Prompt 06: Awaiting runtime WAL checkpoint & heap diagnostic collectors. |
| `diag_verbose_kernel_traces` | `infrastructure_stack` | `diagnostics` | `NOT_APPLIED` | Prompt 06: Awaiting runtime WAL checkpoint & heap diagnostic collectors. |
| `diag_collect_heap_metrics` | `infrastructure_stack` | `diagnostics` | `NOT_APPLIED` | Prompt 06: Awaiting runtime WAL checkpoint & heap diagnostic collectors. |
| `danger_revoke_all_sessions` | `advanced_danger` | `danger` | `ACTION` | ACTION |
| `danger_purge_telemetry` | `advanced_danger` | `danger` | `ACTION` | ACTION |
| `acc_session_timeout_min` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_two_factor_method` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `acc_keyboard_shortcuts_enabled` | `general_organization` | `account` | `NOT_APPLIED` | Prompt 06: Awaiting per-user WebAuthn MFA & idle UI session lock. |
| `comp_subindustry` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_fiscal_year_start` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_tax_id_number` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `comp_business_calendar` | `companies` | `company` | `NOT_APPLIED` | Prompt 06: Awaiting multi-entity & fiscal organization ERP wiring. |
| `usr_session_max_concurrent` | `team_access` | `users` | `NOT_APPLIED` | Prompt 06: Awaiting team provisioning, WebAuthn passkeys & concurrent session caps. |
| `usr_invitation_expiry_hours` | `team_access` | `users` | `NOT_APPLIED` | Prompt 06: Awaiting team provisioning, WebAuthn passkeys & concurrent session caps. |
| `usr_password_min_length` | `team_access` | `users` | `NOT_APPLIED` | Prompt 06: Awaiting team provisioning, WebAuthn passkeys & concurrent session caps. |
| `usr_require_hardware_passkey` | `team_access` | `users` | `NOT_APPLIED` | Prompt 06: Awaiting team provisioning, WebAuthn passkeys & concurrent session caps. |
| `ent_tenant_domain` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `ent_saml_sso_enforced` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `ent_tenant_storage_quota_gb` | `team_access` | `enterprise` | `ENFORCED` | core/records_workspace.py:_storage_quota_bytes |
| `ent_multi_workspace_isolation` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `ent_data_residency_zone` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `ent_authorized_companies` | `team_access` | `enterprise` | `NOT_APPLIED` | Prompt 06: Awaiting enterprise SCIM, SAML SSO & residency routing. |
| `ceo_escalation_protocol` | `ai_agents_employees` | `ai_ceo` | `NOT_APPLIED` | Prompt 04: Awaiting autonomous AI CEO continuous cognition loop & executive council runtime. |
| `ceo_evidence_retention_days` | `ai_agents_employees` | `ai_ceo` | `NOT_APPLIED` | Prompt 04: Awaiting autonomous AI CEO continuous cognition loop & executive council runtime. |
| `wf_agent_budget_monthly` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `wf_lifecycle_auto_retire_idle_hours` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `wf_memory_isolation_mode` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `wf_retries_max` | `ai_agents_employees` | `workflows` | `NOT_APPLIED` | Prompt 04: Awaiting durable Temporal workflow setting bindings. |
| `wf_dag_execution_timeout_min` | `ai_agents_employees` | `workflows` | `NOT_APPLIED` | Prompt 04: Awaiting durable Temporal workflow setting bindings. |
| `wf_auto_compensate_on_fail` | `ai_agents_employees` | `workflows` | `NOT_APPLIED` | Prompt 04: Awaiting durable Temporal workflow setting bindings. |
| `wf_cron_dispatch_enabled` | `ai_agents_employees` | `workflows` | `NOT_APPLIED` | Prompt 04: Awaiting durable Temporal workflow setting bindings. |
| `ai_fallback_provider` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_cost_cap_per_turn_usd` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_request_timeout_seconds` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `tool_allow_network_egress` | `ai_agents_employees` | `tools` | `NOT_APPLIED` | Prompt 05: Awaiting governed tool sandbox & egress controller. |
| `tool_audit_payloads` | `ai_agents_employees` | `tools` | `NOT_APPLIED` | Prompt 05: Awaiting governed tool sandbox & egress controller. |
| `tool_max_execution_duration_sec` | `ai_agents_employees` | `tools` | `NOT_APPLIED` | Prompt 05: Awaiting governed tool sandbox & egress controller. |
| `desk_input_cooldown_ms` | `browser_automation` | `desktop` | `NOT_APPLIED` | Prompt 05: Awaiting desktop robot automation node integration. |
| `desk_screen_masking_enabled` | `browser_automation` | `desktop` | `NOT_APPLIED` | Prompt 05: Awaiting desktop robot automation node integration. |
| `desk_kill_switch_hotkey` | `browser_automation` | `desktop` | `NOT_APPLIED` | Prompt 05: Awaiting desktop robot automation node integration. |
| `browser_download_allowed` | `browser_automation` | `browser` | `NOT_APPLIED` | Prompt 05: Awaiting governed headless browser worker policy integration. |
| `browser_session_isolation` | `browser_automation` | `browser` | `NOT_APPLIED` | Prompt 05: Awaiting governed headless browser worker policy integration. |
| `browser_navigation_timeout_sec` | `browser_automation` | `browser` | `NOT_APPLIED` | Prompt 05: Awaiting governed headless browser worker policy integration. |
| `term_network_isolated` | `browser_automation` | `terminal` | `NOT_APPLIED` | Prompt 05: Awaiting container/cgroup sandboxing runtime in Co-worker node. |
| `term_cgroup_cpu_shares` | `browser_automation` | `terminal` | `NOT_APPLIED` | Prompt 05: Awaiting container/cgroup sandboxing runtime in Co-worker node. |
| `term_allowed_command_prefixes` | `browser_automation` | `terminal` | `ENFORCED` | core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy |
| `mcp_max_connected_servers` | `integrations` | `mcp` | `NOT_APPLIED` | Prompt 06: Awaiting external MCP registry TLS & server pooling. |
| `mcp_json_rpc_timeout_sec` | `integrations` | `mcp` | `NOT_APPLIED` | Prompt 06: Awaiting external MCP registry TLS & server pooling. |
| `mcp_enforce_tls` | `integrations` | `mcp` | `NOT_APPLIED` | Prompt 06: Awaiting external MCP registry TLS & server pooling. |
| `mcp_auth_token` | `integrations` | `mcp` | `NOT_APPLIED` | Prompt 06: Awaiting external MCP registry TLS & server pooling. |
| `a2a_peer_discovery_mode` | `ai_agents_employees` | `a2a` | `NOT_APPLIED` | Prompt 04: Awaiting cross-agent A2A protocol & discovery wiring. |
| `a2a_rate_limit_per_min` | `ai_agents_employees` | `a2a` | `NOT_APPLIED` | Prompt 04: Awaiting cross-agent A2A protocol & discovery wiring. |
| `a2a_cross_company_allowed` | `ai_agents_employees` | `a2a` | `NOT_APPLIED` | Prompt 04: Awaiting cross-agent A2A protocol & discovery wiring. |
| `a2a_message_encryption_cipher` | `ai_agents_employees` | `a2a` | `NOT_APPLIED` | Prompt 04: Awaiting cross-agent A2A protocol & discovery wiring. |
| `integ_oauth_refresh_cadence_hours` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `integ_sync_cadence_minutes` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `integ_auto_revoke_on_anomaly` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `integ_webhook_signature_secret` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `data_semantic_indexing_enabled` | `data_storage_backups` | `data` | `NOT_APPLIED` | Prompt 06: Awaiting semantic indexing & DLP pipeline policy bindings. |
| `data_pii_auto_redaction` | `data_storage_backups` | `data` | `NOT_APPLIED` | Prompt 06: Awaiting semantic indexing & DLP pipeline policy bindings. |
| `data_max_file_upload_mb` | `data_storage_backups` | `data` | `ENFORCED` | core/records_workspace.py:_effective_upload_limit_bytes |
| `data_backup_checksum_verify` | `data_storage_backups` | `data` | `NOT_APPLIED` | Prompt 06: Awaiting semantic indexing & DLP pipeline policy bindings. |
| `fin_strict_dual_signoff_threshold` | `spending_budgets` | `finance` | `NOT_APPLIED` | Prompt 06: Awaiting ERP accounting close & receipt reconciliation. |
| `fin_fiscal_close_lock` | `spending_budgets` | `finance` | `NOT_APPLIED` | Prompt 06: Awaiting ERP accounting close & receipt reconciliation. |
| `fin_auto_receipt_reconciliation` | `spending_budgets` | `finance` | `NOT_APPLIED` | Prompt 06: Awaiting ERP accounting close & receipt reconciliation. |
| `cost_hard_stop_at_threshold` | `billing_plan` | `billing` | `ENFORCED` | core/spend_governor.py:SpendGovernor.evaluate_spend |
| `cost_overage_charge_cap_usd` | `billing_plan` | `billing` | `ENFORCED` | core/spend_governor.py:SpendGovernor.evaluate_spend |
| `sec_max_login_attempts` | `security_compliance` | `security` | `ENFORCED` | core/auth.py:UserManager.authenticate_user |
| `sec_enforce_ip_allowlist` | `security_compliance` | `security` | `NOT_APPLIED` | Prompt 06: Awaiting hardware passkey, device trust & IP allowlist middleware. |
| `sec_passkey_enabled` | `security_compliance` | `security` | `NOT_APPLIED` | Prompt 06: Awaiting hardware passkey, device trust & IP allowlist middleware. |
| `gov_two_person_rule` | `security_compliance` | `governance` | `ENFORCED` | core/settings/approvals.py:SettingsApprovals.decide |
| `gov_risk_threshold_matrix` | `security_compliance` | `governance` | `NOT_APPLIED` | Prompt 06: Awaiting full risk-matrix & sovereign PIN challenge gates. |
| `gov_emergency_escalation_tier` | `security_compliance` | `governance` | `NOT_APPLIED` | Prompt 06: Awaiting full risk-matrix & sovereign PIN challenge gates. |
| `gov_sovereign_override_pin_required` | `security_compliance` | `governance` | `NOT_APPLIED` | Prompt 06: Awaiting full risk-matrix & sovereign PIN challenge gates. |
| `priv_gdpr_compliance_mode` | `security_compliance` | `privacy` | `NOT_APPLIED` | Prompt 06: Awaiting automated DSAR & SIEM export anonymization pipeline. |
| `priv_ai_training_zero_retention` | `security_compliance` | `privacy` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `priv_data_subject_request_window_days` | `security_compliance` | `privacy` | `NOT_APPLIED` | Prompt 06: Awaiting automated DSAR & SIEM export anonymization pipeline. |
| `priv_anonymize_audit_exports` | `security_compliance` | `privacy` | `NOT_APPLIED` | Prompt 06: Awaiting automated DSAR & SIEM export anonymization pipeline. |
| `audit_retention_days` | `audit_activity` | `audit` | `NOT_APPLIED` | Prompt 06: Awaiting external SIEM webhook alerts & scheduled Merkle verifier. |
| `audit_tamper_alert_channel` | `audit_activity` | `audit` | `NOT_APPLIED` | Prompt 06: Awaiting external SIEM webhook alerts & scheduled Merkle verifier. |
| `audit_merkle_validation_cadence_hours` | `audit_activity` | `audit` | `NOT_APPLIED` | Prompt 06: Awaiting external SIEM webhook alerts & scheduled Merkle verifier. |
| `recovery_cold_sync_enabled` | `data_storage_backups` | `recovery` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled off-host backup replication & DR drills. |
| `recovery_rpo_minutes` | `data_storage_backups` | `recovery` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled off-host backup replication & DR drills. |
| `recovery_rto_minutes` | `data_storage_backups` | `recovery` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled off-host backup replication & DR drills. |
| `recovery_drill_auto_schedule` | `data_storage_backups` | `recovery` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled off-host backup replication & DR drills. |
| `mon_circuit_breaker_threshold` | `infrastructure_stack` | `monitoring` | `NOT_APPLIED` | Prompt 06: Awaiting observability probes & circuit-breaker telemetry exporters. |
| `mon_liveness_probe_interval_sec` | `infrastructure_stack` | `monitoring` | `NOT_APPLIED` | Prompt 06: Awaiting observability probes & circuit-breaker telemetry exporters. |
| `mon_drift_check_cadence_min` | `infrastructure_stack` | `monitoring` | `NOT_APPLIED` | Prompt 06: Awaiting observability probes & circuit-breaker telemetry exporters. |
| `mon_telemetry_export_format` | `infrastructure_stack` | `monitoring` | `NOT_APPLIED` | Prompt 06: Awaiting observability probes & circuit-breaker telemetry exporters. |
| `api_bearer_auth_enabled` | `integrations` | `api` | `NOT_APPLIED` | Prompt 06: Awaiting custom developer key vault & per-tenant CORS/IP rules. |
| `api_developer_key_vault` | `integrations` | `api` | `NOT_APPLIED` | Prompt 06: Awaiting custom developer key vault & per-tenant CORS/IP rules. |
| `api_cors_allowed_origins` | `integrations` | `api` | `NOT_APPLIED` | Prompt 06: Awaiting custom developer key vault & per-tenant CORS/IP rules. |
| `api_egress_ip_whitelist` | `integrations` | `api` | `NOT_APPLIED` | Prompt 06: Awaiting custom developer key vault & per-tenant CORS/IP rules. |
| `webhook_retry_max_attempts` | `integrations` | `webhooks` | `NOT_APPLIED` | Prompt 06: Awaiting outbound webhook retry & signing configuration bindings. |
| `webhook_backoff_factor_sec` | `integrations` | `webhooks` | `NOT_APPLIED` | Prompt 06: Awaiting outbound webhook retry & signing configuration bindings. |
| `webhook_signing_algorithm` | `integrations` | `webhooks` | `NOT_APPLIED` | Prompt 06: Awaiting outbound webhook retry & signing configuration bindings. |
| `webhook_egress_timeout_sec` | `integrations` | `webhooks` | `NOT_APPLIED` | Prompt 06: Awaiting outbound webhook retry & signing configuration bindings. |
| `loc_base_locale` | `general_organization` | `localization` | `ENFORCED` | web/ura_settings.js:apply |
| `loc_number_format` | `general_organization` | `localization` | `ENFORCED` | core/company_setup/service.py:CompanySetupService.preferences |
| `loc_first_day_of_week` | `general_organization` | `localization` | `NOT_APPLIED` | Prompt 06: Awaiting regional workspace scheduling & multi-timezone rules. |
| `loc_currency_display` | `general_organization` | `localization` | `ENFORCED` | core/company_setup/service.py:CompanySetupService.preferences |
| `app_reduced_motion` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `app_navigation_density` | `appearance_accessibility` | `appearance` | `NOT_APPLIED` | Prompt 06: Awaiting extended shell layout density modes. |
| `app_font_scale_pct` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `adv_kernel_cache_ttl_sec` | `advanced_danger` | `advanced` | `NOT_APPLIED` | Prompt 06: Awaiting kernel cache & quarantine runtime controls. |
| `adv_isolate_quarantine_mode` | `advanced_danger` | `advanced` | `NOT_APPLIED` | Prompt 06: Awaiting kernel cache & quarantine runtime controls. |
| `adv_verbose_kernel_traces` | `advanced_danger` | `advanced` | `NOT_APPLIED` | Prompt 06: Awaiting kernel cache & quarantine runtime controls. |
| `diag_inference_ping_interval_sec` | `infrastructure_stack` | `diagnostics` | `NOT_APPLIED` | Prompt 06: Awaiting runtime WAL checkpoint & heap diagnostic collectors. |
| `diag_active_subsystem_probe` | `infrastructure_stack` | `diagnostics` | `NOT_APPLIED` | Prompt 06: Awaiting runtime WAL checkpoint & heap diagnostic collectors. |
| `ai_openrouter_enabled` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_openrouter_api_key` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_openrouter_base_url` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_gemini_enabled` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_openai_compatible_enabled` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_openai_compatible_api_key` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_anthropic_enabled` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_anthropic_api_key` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_ollama_enabled` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `ai_ollama_base_url` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `llm_provider_retries` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_model_cost_mode` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_tenant_data_class` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_model_planning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_planning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_reasoning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_reasoning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_coding` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_coding` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_summarising` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_summarising` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_extraction` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_extraction` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_vision` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_vision` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_embeddings` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_embeddings` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_model_chat` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_fallback_chat` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_input_tokens_per_request` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.chat |
| `ai_max_output_tokens_planning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_reasoning` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_coding` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_summarising` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_extraction` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_vision` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_embeddings` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `ai_max_output_tokens_chat` | `ai_agents_employees` | `ai_providers` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_task_route |
| `usage_daily_tokens_cap_agent` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `usage_daily_tokens_cap_department` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `usage_daily_tokens_cap_company` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `usage_monthly_tokens_cap` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `usage_token_cap_action` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.check_token_caps |
| `usage_alert_50_pct` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.record_usage_ledger |
| `usage_alert_80_pct` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.record_usage_ledger |
| `usage_alert_100_pct` | `spending_budgets` | `usage` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.record_usage_ledger |
| `agent_behavior_preset` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.effective_parallel_limit |
| `agent_self_check_rounds` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `agent_research_depth_sources` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `agent_retries_per_step` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `agent_speed_vs_quality` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `agent_creativity_level` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/llm_runtime.py:LLMRuntime.resolve_config |
| `agent_answer_length` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `agent_tool_breadth` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_scheduler.py:WorkforceScheduler.behavior_profile |
| `ceo_working_hours` | `ai_agents_employees` | `ai_ceo` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `ceo_answer_tone` | `ai_agents_employees` | `ai_ceo` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `agent_enabled` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `agent_disabled_types` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `employee_enabled` | `ai_agents_employees` | `workforce` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `department_enabled` | `general_organization` | `organization` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `tools_disabled_list` | `ai_agents_employees` | `tools` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `skills_disabled_list` | `ai_agents_employees` | `tools` | `ENFORCED` | core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed |
| `integrations_disabled_list` | `integrations` | `integrations` | `NOT_APPLIED` | Prompt 06: Awaiting Nango OAuth sync & webhook integration plane. |
| `training_programmes_enabled` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `training_cadence` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `agent_memory_enabled` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `agent_memory_retention_days` | `ai_agents_employees` | `workforce` | `NOT_APPLIED` | Prompt 04: Awaiting training programme scheduler & long-term agent memory governance. |
| `coworker_enabled` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `coworker_computer_node` | `browser_automation` | `coworker` | `NOT_APPLIED` | Prompt 05: Awaiting Co-worker desktop/browser node runner & screenshot lifecycle. |
| `coworker_cap_browser` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `coworker_cap_desktop` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `coworker_cap_terminal` | `browser_automation` | `coworker` | `ENFORCED` | core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy |
| `coworker_cap_github` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `coworker_allowed_apps` | `browser_automation` | `coworker` | `NOT_APPLIED` | Prompt 05: Awaiting Co-worker desktop/browser node runner & screenshot lifecycle. |
| `coworker_allowed_websites` | `browser_automation` | `coworker` | `NOT_APPLIED` | Prompt 05: Awaiting Co-worker desktop/browser node runner & screenshot lifecycle. |
| `coworker_working_hours` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `coworker_screenshot_retention_days` | `browser_automation` | `coworker` | `NOT_APPLIED` | Prompt 05: Awaiting Co-worker desktop/browser node runner & screenshot lifecycle. |
| `coworker_human_takeover_triggers` | `browser_automation` | `coworker` | `ENFORCED` | core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt |
| `term_denied_command_prefixes` | `browser_automation` | `terminal` | `ENFORCED` | core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy |
| `storage_backend_mode` | `data_storage_backups` | `files` | `NOT_APPLIED` | Prompt 06: Awaiting external S3/R2 & backup verification workers. |
| `storage_s3_endpoint` | `data_storage_backups` | `files` | `NOT_APPLIED` | Prompt 06: Awaiting external S3/R2 & backup verification workers. |
| `storage_s3_bucket` | `data_storage_backups` | `files` | `NOT_APPLIED` | Prompt 06: Awaiting external S3/R2 & backup verification workers. |
| `storage_s3_region` | `data_storage_backups` | `files` | `NOT_APPLIED` | Prompt 06: Awaiting external S3/R2 & backup verification workers. |
| `storage_exports_destination` | `data_storage_backups` | `files` | `NOT_APPLIED` | Prompt 06: Awaiting external S3/R2 & backup verification workers. |
| `records_default_location` | `data_storage_backups` | `records` | `NOT_APPLIED` | Prompt 06: Awaiting automated records deduplication & default folder routing. |
| `records_retention_years_financial` | `data_storage_backups` | `records` | `ENFORCED` | core/records_workspace.py:RecordFolderService.create_document |
| `records_retention_years_legal` | `data_storage_backups` | `records` | `ENFORCED` | core/records_workspace.py:RecordFolderService.create_document |
| `records_retention_years_hr` | `data_storage_backups` | `records` | `ENFORCED` | core/records_workspace.py:RecordFolderService.create_document |
| `records_retention_years_general` | `data_storage_backups` | `records` | `ENFORCED` | core/records_workspace.py:RecordFolderService.create_document |
| `files_antivirus_enabled` | `data_storage_backups` | `files` | `ENFORCED` | core/records_workspace.py:RecordFolderService._scan_and_store_bytes |
| `rep_frequency` | `reports_documents` | `reports` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `rep_email` | `reports_documents` | `reports` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `rep_include_profit` | `reports_documents` | `reports` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `rep_include_sales` | `reports_documents` | `reports` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `rep_include_security` | `reports_documents` | `reports` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `rep_export_format` | `reports_documents` | `reports` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled report generator & folder export worker. |
| `rep_retention_days` | `reports_documents` | `reports` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled report generator & folder export worker. |
| `doc_default_folder` | `reports_documents` | `reports` | `NOT_APPLIED` | Prompt 06: Awaiting scheduled report generator & folder export worker. |
| `app_accent_color` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `app_sidebar_mode` | `appearance_accessibility` | `appearance` | `ENFORCED` | web/ura_settings.js:apply |
| `loc_clock_format` | `general_organization` | `localization` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `loc_region` | `general_organization` | `localization` | `NOT_APPLIED` | Prompt 06: Awaiting regional workspace scheduling & multi-timezone rules. |
| `notify_approvals` | `notifications` | `notifications` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `notify_security` | `notifications` | `notifications` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `notify_reports` | `notifications` | `notifications` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `notify_builds` | `notifications` | `notifications` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `notify_quiet_hours` | `notifications` | `notifications` | `ENFORCED` | web/ura_core.js:applyServerValuesToCache |
| `ui_hidden_nav_screens` | `general_organization` | `account` | `ENFORCED` | web/ura_shell.js:renderNav |
| `ui_show_terminal` | `general_organization` | `account` | `ENFORCED` | web/ura_shell.js:renderNav; web/ura_screens.js:isHidden |
| `safe_mode_enabled` | `security_compliance` | `governance` | `ENFORCED` | core/settings/service.py:SettingsV2Service.activate_safe_mode |
| `plat_terminal_hard_deny_list` | `browser_automation` | `terminal` | `LOCKED_BY_PLATFORM` | core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_forbidden |
| `plat_data_class_firewall` | `ai_agents_employees` | `ai` | `LOCKED_BY_PLATFORM` | core/llm_runtime.py:LLMRuntime.chat |
| `plat_secret_masking_policy` | `security_compliance` | `privacy` | `LOCKED_BY_PLATFORM` | core/settings/service.py:SettingsV2Service.export_settings |
| `plat_tenant_isolation_rls` | `team_access` | `enterprise` | `LOCKED_BY_PLATFORM` | core/settings/rbac.py:can_access_company |
| `plat_one_company_per_login` | `companies` | `company` | `LOCKED_BY_PLATFORM` | core/company_tenancy.py:acquire_company_lock |
| `plat_reserved_owner_decisions` | `security_compliance` | `governance` | `LOCKED_BY_PLATFORM` | core/settings/approvals.py:SettingsApprovals.decide |
