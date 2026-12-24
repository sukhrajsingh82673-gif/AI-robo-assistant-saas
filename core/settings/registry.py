"""Typed, schema-driven settings registry.

The legacy ``SETTINGS_DEFINITIONS`` remain the data source so no key is lost.
This module adds the enterprise metadata the old entries never had:

* ``section`` and ``allowed_scopes``
* ``required_permission`` and ``sensitive``
* ``requires_restart`` and ``enforced_by``
* ``status``: live / coming_soon / hidden / action
* declarative validation

A definition may be ``live`` only when it names a real enforcement point.
Everything else is explicitly ``coming_soon`` or ``hidden``, which is what keeps
the UI honest.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.settings.definitions import (
    CATEGORIES_CATALOG,
    SETTINGS_DEFINITIONS,
)
from core.settings.models import (
    SCOPE_BROAD_TO_SPECIFIC,
    SettingDefinition,
    SettingStatus,
    ScopeType,
    ValidationSpec,
)
from core.settings.truth import behavior_test_for, enforcement_status
from core.settings.sections import (
    CATEGORY_TO_SECTION,
    SECTIONS,
    SECTION_IDS,
    section_for_category,
)

KNOWN_PERMISSIONS = frozenset(
    {
        "settings.read",
        "settings.write",
        "settings.lock",
        "secrets.manage",
        "security.manage",
        "billing.manage",
        "agents.manage",
        "users.manage",
        "audit.read",
        "infrastructure.manage",
        "danger.manage",
    }
)

# Write permission required for a definition.  Reads always require
# settings.read; audit-specific reads additionally require audit.read in Phase 2.
PERMISSION_BY_CATEGORY: Dict[str, str] = {
    "host": "security.manage",
    "security": "security.manage",
    "audit": "security.manage",
    "governance": "security.manage",
    "privacy": "security.manage",
    "compliance": "security.manage",
    "enterprise": "security.manage",
    "finance": "billing.manage",
    "usage": "billing.manage",
    "billing": "billing.manage",
    "ai": "agents.manage",
    "ai_providers": "agents.manage",
    "ai_ceo": "agents.manage",
    "workforce": "agents.manage",
    "agent_factory": "agents.manage",
    "missions": "agents.manage",
    "workflows": "agents.manage",
    "tools": "agents.manage",
    "a2a": "agents.manage",
    "mcp": "agents.manage",
    "desktop": "agents.manage",
    "browser": "agents.manage",
    "terminal": "agents.manage",
    "openhands": "agents.manage",
    "coworker": "agents.manage",
    "reports": "settings.write",
    "users": "users.manage",
    "approvals": "settings.write",
}
DEFAULT_WRITE_PERMISSION = "settings.write"

# The only keys with a runtime reader outside the settings subsystem.  Every
# entry here was verified by the Phase 0 audit.  Keep this map small and exact.
ENFORCED_BY: Dict[str, str] = {
    "ai_master_enablement": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_provider": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_model": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_api_key": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_temperature": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_max_tokens": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_timeout_seconds": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ceo_autonomy_level": "core/executive_decision.py:ExecutiveDecisionEngine",
    "ceo_spending_limit": "core/executive_decision.py:ExecutiveDecisionEngine",
    "fin_high_expense_approval": "core/executive_decision.py:ExecutiveDecisionEngine; core/enterprise_finance.py",
    "host_emergency_stop": "core/executive_decision.py; core/spend_governor.py; core/agent_factory_runtime.py; core/browser_use_execution_runtime.py; api_server.py:RoboAssistantRequestHandler",
    "host_killswitch_finances": "core/spend_governor.py:SpendGovernor.evaluate_spend",
    "gov_kill_switch_active": "core/browser_use_execution_runtime.py:BrowserKillSwitch.is_killed",
    "cost_global_budget_monthly": "core/spend_governor.py:SpendGovernor.evaluate_spend",
    "wf_max_concurrent_agents": "core/agent_factory_runtime.py:GovernedAgentFactory",
    "wf_autonomous_spawning": "core/agent_factory_runtime.py:GovernedAgentFactory",
    "term_execution_enabled": "api_server.py:POST /api/terminal/execute",
    "term_max_lease_seconds": "api_server.py:POST /api/terminal/execute",
    "assistant_show_button": "web/ura_assistant.js:applyAssistantSettings",
    "assistant_open_as": "web/ura_assistant.js:applyAssistantSettings",
    "assistant_default_scope": "web/ura_assistant.js:applyAssistantSettings",
    "assistant_confirmations": "core/ura_assistant_service.py:URAAssistantService.stream",
    "assistant_remember_conversations": "core/ura_assistant_service.py:URAAssistantService.stream",
    "assistant_background_work": "core/ura_assistant_service.py:URAAssistantService.create_job",
    "assistant_meetings_enabled": "api_server.py:_ura_meeting_access",
    "assistant_web_access": "core/ura_assistant_web.py:load_web_access",
    "assistant_web_allowlist": "core/ura_assistant_web.py:load_web_access",
    "assistant_web_blocklist": "core/ura_assistant_web.py:load_web_access",
    "assistant_meeting_recording_notice": "core/ura_assistant_meetings.py:recording_notice",
    # --- Prompt 03 wired enforcers ---
    "ai_openrouter_enabled": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openrouter_api_key": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openrouter_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openrouter_http_referer": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openrouter_x_title": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openrouter_rpm_limit": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_openrouter_daily_limit": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_gemini_enabled": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_gemini_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openai_compatible_enabled": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openai_compatible_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_openai_compatible_api_key": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_anthropic_enabled": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_anthropic_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_anthropic_api_key": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_thinking_budget_planning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_reasoning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_coding": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_summarising": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_extraction": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_vision": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_embeddings": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_thinking_budget_chat": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_ollama_enabled": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_ollama_base_url": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "llm_provider_retries": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_model_cost_mode": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_tenant_data_class": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_model_planning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_reasoning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_coding": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_summarising": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_extraction": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_vision": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_embeddings": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_model_chat": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_planning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_reasoning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_coding": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_summarising": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_extraction": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_vision": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_embeddings": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_fallback_chat": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_input_tokens_per_request": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_max_output_tokens_planning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_reasoning": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_coding": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_summarising": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_extraction": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_vision": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_embeddings": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "ai_max_output_tokens_chat": "core/llm_runtime.py:LLMRuntime.resolve_task_route",
    "usage_daily_tokens_cap_agent": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "usage_daily_tokens_cap_department": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "usage_daily_tokens_cap_company": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "usage_monthly_tokens_cap": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "usage_token_cap_action": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "usage_alert_50_pct": "core/llm_runtime.py:LLMRuntime.record_usage_ledger",
    "usage_alert_80_pct": "core/llm_runtime.py:LLMRuntime.record_usage_ledger",
    "usage_alert_100_pct": "core/llm_runtime.py:LLMRuntime.record_usage_ledger",
    "agent_behavior_preset": "core/workforce_scheduler.py:WorkforceScheduler.effective_parallel_limit",
    "agent_self_check_rounds": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "agent_research_depth_sources": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "agent_retries_per_step": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "agent_creativity_level": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "agent_enabled": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "agent_disabled_types": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "employee_enabled": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "department_enabled": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "tools_disabled_list": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "coworker_enabled": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "coworker_working_hours": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "coworker_cap_browser": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "coworker_cap_desktop": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "coworker_cap_terminal": "core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy",
    "coworker_cap_github": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "coworker_human_takeover_triggers": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "term_allowed_command_prefixes": "core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy",
    "term_denied_command_prefixes": "core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_settings_policy",
    "files_max_upload_mb": "core/records_workspace.py:_effective_upload_limit_bytes",
    "files_antivirus_enabled": "core/records_workspace.py:RecordFolderService._scan_and_store_bytes",
    "ent_tenant_storage_quota_gb": "core/records_workspace.py:_storage_quota_bytes",
    "records_retention_years_financial": "core/records_workspace.py:RecordFolderService.create_document",
    "records_retention_years_legal": "core/records_workspace.py:RecordFolderService.create_document",
    "records_retention_years_hr": "core/records_workspace.py:RecordFolderService.create_document",
    "records_retention_years_general": "core/records_workspace.py:RecordFolderService.create_document",
    "app_theme": "web/ura_settings.js:apply",
    "app_accent_color": "web/ura_settings.js:apply",
    "acc_density": "web/ura_settings.js:apply",
    "app_sidebar_mode": "web/ura_settings.js:apply",
    "app_font_scale_pct": "web/ura_settings.js:apply",
    "app_reduced_motion": "web/ura_settings.js:apply",
    "app_high_contrast": "web/ura_settings.js:apply",
    "loc_base_locale": "web/ura_settings.js:apply",
    "ui_hidden_nav_screens": "web/ura_shell.js:renderNav",
    "ui_show_terminal": "web/ura_shell.js:renderNav; web/ura_screens.js:isHidden",
    # Prompt 03b newly wired & verified runtime enforcers
    "ai_gemini_api_token": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_prompt_injection_guard": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_cost_cap_per_turn_usd": "core/llm_runtime.py:LLMRuntime.chat",
    "ai_request_timeout_seconds": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_circuit_breaker_retries": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_primary_provider": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_fallback_provider": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "ai_reasoning_depth": "core/llm_runtime.py:LLMRuntime.resolve_config",
    "priv_ai_training_zero_retention": "core/llm_runtime.py:LLMRuntime.chat",
    "agent_speed_vs_quality": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "agent_answer_length": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "agent_tool_breadth": "core/workforce_scheduler.py:WorkforceScheduler.behavior_profile",
    "skills_disabled_list": "core/workforce_architecture.py:WorkforceArchitecture.check_dispatch_allowed",
    "host_killswitch_desktop": "core/coworker/background_dispatcher.py:BackgroundMissionDispatcher.submit_background_prompt",
    "cost_overage_charge_cap_usd": "core/spend_governor.py:SpendGovernor.evaluate_spend",
    "cost_hard_stop_at_threshold": "core/spend_governor.py:SpendGovernor.evaluate_spend",
    "cost_alert_threshold_pct": "core/llm_runtime.py:LLMRuntime.check_token_caps",
    "sec_max_login_attempts": "core/auth.py:UserManager.authenticate_user",
    "sec_require_mfa": "core/company_setup/service.py:CompanySetupService._mfa_required",
    "company_delete_recovery_days": "core/company_setup/service.py:CompanySetupService._recovery_days",
    "comp_base_currency": "core/company_setup/service.py:CompanySetupService.preferences",
    "comp_operating_timezones": "core/company_setup/service.py:CompanySetupService.preferences",
    "loc_number_format": "core/company_setup/service.py:CompanySetupService.preferences",
    "loc_currency_display": "core/company_setup/service.py:CompanySetupService.preferences",
    "loc_reporting_timezone": "web/ura_core.js:applyServerValuesToCache",
    "loc_date_format": "web/ura_core.js:applyServerValuesToCache",
    "loc_clock_format": "web/ura_core.js:applyServerValuesToCache",
    "ceo_working_hours": "web/ura_core.js:applyServerValuesToCache",
    "ceo_answer_tone": "web/ura_core.js:applyServerValuesToCache",
    "notify_approvals": "web/ura_core.js:applyServerValuesToCache",
    "notify_security": "web/ura_core.js:applyServerValuesToCache",
    "notify_reports": "web/ura_core.js:applyServerValuesToCache",
    "notify_builds": "web/ura_core.js:applyServerValuesToCache",
    "notify_quiet_hours": "web/ura_core.js:applyServerValuesToCache",
    "rep_frequency": "web/ura_core.js:applyServerValuesToCache",
    "rep_email": "web/ura_core.js:applyServerValuesToCache",
    "rep_include_profit": "web/ura_core.js:applyServerValuesToCache",
    "rep_include_sales": "web/ura_core.js:applyServerValuesToCache",
    "rep_include_security": "web/ura_core.js:applyServerValuesToCache",
    "comm_smtp_server": "core/company_setup/email_adapter.py:ExportEmailAdapter.send",
    "comm_smtp_port": "core/company_setup/email_adapter.py:ExportEmailAdapter.send",
    "comm_sender_identity": "core/company_setup/email_adapter.py:ExportEmailAdapter.send",
    "comm_tls_enforced": "core/company_setup/email_adapter.py:ExportEmailAdapter.send",
    "rbac_two_person_rule": "core/settings/approvals.py:SettingsApprovals.decide",
    "gov_two_person_rule": "core/settings/approvals.py:SettingsApprovals.decide",
    "data_max_file_upload_mb": "core/records_workspace.py:_effective_upload_limit_bytes",
    "safe_mode_enabled": "core/settings/service.py:SettingsV2Service.activate_safe_mode",
    "plat_terminal_hard_deny_list": "core/universal_terminal/security_gateway.py:TerminalSecurityGateway.check_forbidden",
    "plat_data_class_firewall": "core/llm_runtime.py:LLMRuntime.chat",
    "plat_secret_masking_policy": "core/settings/service.py:SettingsV2Service.export_settings",
    "plat_tenant_isolation_rls": "core/settings/rbac.py:can_access_company",
    "plat_one_company_per_login": "core/company_tenancy.py:acquire_company_lock",
    "plat_reserved_owner_decisions": "core/settings/approvals.py:SettingsApprovals.decide",
    "training_programmes_enabled": "core/org_builder/training.py:seed_training_programmes",
    "training_cadence": "core/org_builder/training.py:seed_training_programmes",
    "tools_sandboxed_exec": "core/org_builder/capability_gap.py:resolve_capability_gap",
    "tools_authority_ceiling": "core/org_builder/capability_gap.py:resolve_capability_gap",
    "tool_allow_network_egress": "core/org_builder/capability_gap.py:resolve_capability_gap",
    "org_evolve_rpm_limit": "core/org_builder/evolution.py:check_evolve_rate_limit",
    "org_max_extra_departments": "core/org_builder/builder.py:validate_tailored_output",
    "org_auto_enqueue_tailoring": "core/org_builder/builder.py:should_auto_enqueue_tailoring",
    "coworker_allowed_apps": "core/coworker/node_policy.py:evaluate_node_task_policy",
    "coworker_allowed_websites": "core/coworker/node_policy.py:evaluate_node_task_policy",
    "coworker_screenshot_retention_days": "core/coworker/computer_node.py:submit_task_result",
    "coworker_workspace_dir": "core/coworker/computer_node.py:pair_node",
    "coworker_github_allowed_repos": "core/coworker/node_policy.py:evaluate_node_task_policy",
    "coworker_github_token_ref": "core/coworker/github_pr.py:_resolve_github_token",
    "coworker_github_token": "core/coworker/github_pr.py:_resolve_github_token",
    "self_improvement_enabled": "core/coworker/improvement_loop.py:run_improvement_loop",
    "self_improvement_repo": "core/coworker/improvement_loop.py:run_improvement_loop",
}

NOT_APPLIED_BASELINE_MAX = 154

# Prompt target assignment for every unapplied category/setting waiting on later prompts.
WAITING_PROMPT_BY_CATEGORY: Dict[str, Tuple[str, str]] = {
    "ai_ceo": ("Prompt 04", "Awaiting autonomous AI CEO continuous cognition loop & executive council runtime."),
    "agent_factory": ("Prompt 04", "Awaiting Agent Factory simulation gate integration."),
    "workforce": ("Prompt 04", "Awaiting training programme scheduler & long-term agent memory governance."),
    "missions": ("Prompt 04", "Awaiting mission orchestrator outcome verifier integration."),
    "workflows": ("Prompt 04", "Awaiting durable Temporal workflow setting bindings."),
    "a2a": ("Prompt 04", "Awaiting cross-agent A2A protocol & discovery wiring."),
    "coworker": ("Prompt 05", "Awaiting Co-worker desktop/browser node runner & screenshot lifecycle."),
    "desktop": ("Prompt 05", "Awaiting desktop robot automation node integration."),
    "browser": ("Prompt 05", "Awaiting governed headless browser worker policy integration."),
    "openhands": ("Prompt 05", "Awaiting OpenHands sandboxing node wiring."),
    "terminal": ("Prompt 05", "Awaiting container/cgroup sandboxing runtime in Co-worker node."),
    "tools": ("Prompt 05", "Awaiting governed tool sandbox & egress controller."),
    "features": ("Prompt 05", "Awaiting HAL multimodal worker rollout."),
    "company": ("Prompt 06", "Awaiting multi-entity & fiscal organization ERP wiring."),
    "organization": ("Prompt 06", "Awaiting full org hierarchy & delegation graph enforcement."),
    "users": ("Prompt 06", "Awaiting team provisioning, WebAuthn passkeys & concurrent session caps."),
    "localization": ("Prompt 06", "Awaiting regional workspace scheduling & multi-timezone rules."),
    "communication": ("Prompt 06", "Awaiting org-wide dispatch rate-limiting gateway."),
    "notifications": ("Prompt 06", "Awaiting SMS escalation & digest notification worker."),
    "reports": ("Prompt 06", "Awaiting scheduled report generator & folder export worker."),
    "finance": ("Prompt 06", "Awaiting ERP accounting close & receipt reconciliation."),
    "billing": ("Prompt 06", "Awaiting external billing & plan-tier metering webhook wiring."),
    "usage": ("Prompt 06", "Awaiting live usage alert dispatch integrations."),
    "data": ("Prompt 06", "Awaiting semantic indexing & DLP pipeline policy bindings."),
    "files": ("Prompt 06", "Awaiting external S3/R2 & backup verification workers."),
    "records": ("Prompt 06", "Awaiting automated records deduplication & default folder routing."),
    "privacy": ("Prompt 06", "Awaiting automated DSAR & SIEM export anonymization pipeline."),
    "compliance": ("Prompt 06", "Awaiting compliance profile rule packs."),
    "audit": ("Prompt 06", "Awaiting external SIEM webhook alerts & scheduled Merkle verifier."),
    "security": ("Prompt 06", "Awaiting hardware passkey, device trust & IP allowlist middleware."),
    "governance": ("Prompt 06", "Awaiting full risk-matrix & sovereign PIN challenge gates."),
    "approvals": ("Prompt 06", "Awaiting scheduled auto-escalation worker."),
    "enterprise": ("Prompt 06", "Awaiting enterprise SCIM, SAML SSO & residency routing."),
    "integrations": ("Prompt 06", "Awaiting Nango OAuth sync & webhook integration plane."),
    "mcp": ("Prompt 06", "Awaiting external MCP registry TLS & server pooling."),
    "api": ("Prompt 06", "Awaiting custom developer key vault & per-tenant CORS/IP rules."),
    "webhooks": ("Prompt 06", "Awaiting outbound webhook retry & signing configuration bindings."),
    "recovery": ("Prompt 06", "Awaiting scheduled off-host backup replication & DR drills."),
    "monitoring": ("Prompt 06", "Awaiting observability probes & circuit-breaker telemetry exporters."),
    "diagnostics": ("Prompt 06", "Awaiting runtime WAL checkpoint & heap diagnostic collectors."),
    "account": ("Prompt 06", "Awaiting per-user WebAuthn MFA & idle UI session lock."),
    "appearance": ("Prompt 06", "Awaiting extended shell layout density modes."),
    "advanced": ("Prompt 06", "Awaiting kernel cache & quarantine runtime controls."),
    "host": ("Prompt 06", "Awaiting multi-node host orchestration."),
}

# Text values that should be redacted in audit/API even though they are not
# credentials.  Extend deliberately; do not infer from category names.
SENSITIVE_TEXT_KEYS = {
    "acc_email",
    "comp_tax_id_number",
    "notify_escalation_sms_number",
}

# Values that need a process restart or a subsystem reconnect before they take
# effect.  This is metadata for the UI; Phase 2 will enforce it.
REQUIRES_RESTART = {
    "llm_provider",
    "llm_model",
    "llm_base_url",
    "llm_api_key",
    "llm_timeout_seconds",
    "ai_gemini_api_token",
    "api_rate_limit_rpm",
    "api_bearer_auth_enabled",
    "api_cors_allowed_origins",
    "api_egress_ip_whitelist",
    "api_developer_key_vault",
    "ent_data_residency_zone",
    "mon_health_probe_interval_s",
    "mon_liveness_probe_interval_sec",
    "mon_circuit_breaker_threshold",
    "mon_drift_check_cadence_min",
    "diag_wal_auto_checkpoint",
    "diag_inference_ping_interval_sec",
    "adv_kernel_cache_ttl_sec",
    "adv_isolate_quarantine_mode",
    "rec_auto_snapshot_frequency",
    "recovery_cold_sync_enabled",
    "recovery_rpo_minutes",
    "recovery_rto_minutes",
    "recovery_drill_auto_schedule",
    "flag_hal_multimodal",
}

# Plan or feature gates.  A gated definition is still real; the gate decides
# whether the control is visible for the tenant's plan.
PLAN_GATES: Dict[str, str] = {
    "flag_hal_multimodal": "feature:hal_multimodal",
    "bill_plan_tier": "plan",
    "ent_scim_provisioning": "plan:enterprise",
    "ent_saml_sso_enforced": "plan:enterprise",
    "ent_multi_workspace_isolation": "plan:enterprise",
    "ent_data_residency_zone": "plan:enterprise",
    "ent_tenant_storage_quota_gb": "plan:enterprise",
    "priv_gdpr_compliance_mode": "compliance:gdpr",
    "comp_regulatory_profile": "compliance:profile",
    "rec_auto_snapshot_frequency": "plan:backup",
    "recovery_drill_auto_schedule": "plan:backup",
    "api_developer_key_vault": "plan:developer",
    "usr_require_hardware_passkey": "plan:identity",
    "sec_passkey_enabled": "plan:identity",
}

# Host-scoped definitions can be overridden by Organization and Company.
# Company-scoped definitions can also be set per department or agent.
# User-scoped definitions inherit Organization/Company defaults but resolve at
# the user.
HOST_SCOPES: Tuple[ScopeType, ...] = (
    ScopeType.PLATFORM,
    ScopeType.ORGANIZATION,
    ScopeType.COMPANY,
)
COMPANY_SCOPES: Tuple[ScopeType, ...] = (
    ScopeType.ORGANIZATION,
    ScopeType.COMPANY,
    ScopeType.DEPARTMENT,
    ScopeType.AGENT,
)
USER_SCOPES: Tuple[ScopeType, ...] = (
    ScopeType.ORGANIZATION,
    ScopeType.COMPANY,
    ScopeType.USER,
)


def _allowed_scopes(definition: Dict[str, Any], secret: bool) -> Tuple[ScopeType, ...]:
    key = str(definition["id"])
    if secret and key in {
        "llm_api_key",
        "ai_gemini_api_token",
        "mcp_auth_token",
        "integ_webhook_signature_secret",
        "api_developer_key_vault",
    }:
        return HOST_SCOPES
    legacy_scope = str(definition.get("scope", "Company"))
    if legacy_scope == "Host":
        return HOST_SCOPES
    if legacy_scope == "User":
        return USER_SCOPES
    return COMPANY_SCOPES


def _validation_for(definition: Dict[str, Any]) -> ValidationSpec:
    value_type = str(definition.get("type", "text"))
    options = tuple(definition.get("options") or ())
    default = definition.get("default")
    integer = isinstance(default, int) and not isinstance(default, bool)
    return ValidationSpec(
        value_type=value_type,
        min_value=definition.get("min"),
        max_value=definition.get("max"),
        options=options,
        max_length=2048 if value_type in ("text", "token") else None,
        integer=integer,
        allow_empty=value_type not in ("number", "currency", "slider"),
    )


def _status_for(definition: Dict[str, Any], enforced_by: Optional[str]) -> SettingStatus:
    value_type = str(definition.get("type", ""))
    editable_by = str(definition.get("editable_by", "OWNER"))
    if value_type == "button_action":
        return SettingStatus.ACTION
    if editable_by == "READ_ONLY" or value_type == "status":
        return SettingStatus.HIDDEN
    if enforced_by:
        return SettingStatus.LIVE
    return SettingStatus.COMING_SOON


def _required_permission(definition: Dict[str, Any], secret: bool) -> str:
    if secret:
        return "secrets.manage"
    category = str(definition.get("category", ""))
    if category in ("secrets",):
        return "secrets.manage"
    return PERMISSION_BY_CATEGORY.get(category, DEFAULT_WRITE_PERMISSION)


def build_definition(raw: Dict[str, Any]) -> SettingDefinition:
    key = str(raw["id"])
    category = str(raw.get("category", ""))
    secret = bool(raw.get("secret"))
    sensitive = secret or key in SENSITIVE_TEXT_KEYS
    enforced_by = ENFORCED_BY.get(key)
    value_type = str(raw.get("type", "text"))
    status_val = _status_for(raw, enforced_by)
    is_platform_locked = str(raw.get("editable_by", "")) == "PLATFORM_LOCKED"
    waiting_prompt: Optional[str] = None
    waiting_reason = ""
    if status_val is SettingStatus.COMING_SOON and not enforced_by:
        wp = WAITING_PROMPT_BY_CATEGORY.get(category) or ("Prompt 06", "Awaiting later subsystem rollout.")
        waiting_prompt = wp[0]
        waiting_reason = wp[1]
    return SettingDefinition(
        key=key,
        section=section_for_category(category),
        category=category,
        label=str(raw.get("name", key)),
        description=str(raw.get("desc", "") or ""),
        value_type=value_type,
        default=raw.get("default"),
        validation=_validation_for(raw),
        allowed_scopes=_allowed_scopes(raw, secret),
        required_permission=_required_permission(raw, secret),
        sensitive=sensitive,
        secret=secret,
        requires_restart=key in REQUIRES_RESTART,
        enforced_by=enforced_by,
        status=status_val,
        risk=str(raw.get("risk", "LOW")),
        editable_by=str(raw.get("editable_by", "OWNER")),
        plan_gate=PLAN_GATES.get(key),
        unit=raw.get("unit"),
        legacy_scope=raw.get("scope"),
        requires_approval=bool(raw.get("requires_approval")),
        is_ceo_managed=bool(raw.get("is_ceo_managed")),
        action_id=key if value_type == "button_action" else None,
        hint=str(raw.get("hint", "") or ""),
        suggestion=raw.get("suggestion"),
        reason=str(raw.get("reason", "") or ""),
        waiting_on_prompt=waiting_prompt,
        waiting_reason=waiting_reason,
        locked_by_platform=is_platform_locked,
    )


class SettingsRegistry:
    """Immutable registry built once from the canonical definitions."""

    def __init__(self, raw_definitions: Optional[Sequence[Dict[str, Any]]] = None):
        source = raw_definitions if raw_definitions is not None else SETTINGS_DEFINITIONS
        self._definitions: Tuple[SettingDefinition, ...] = tuple(
            build_definition(raw) for raw in source
        )
        self._by_key: Dict[str, SettingDefinition] = {d.key: d for d in self._definitions}
        self._categories = tuple(CATEGORIES_CATALOG)
        self._category_ids = {str(category["id"]) for category in self._categories}
        self._by_category: Dict[str, List[SettingDefinition]] = {}
        self._by_section: Dict[str, List[SettingDefinition]] = {section_id: [] for section_id in SECTION_IDS}
        for definition in self._definitions:
            self._by_category.setdefault(definition.category, []).append(definition)
            self._by_section.setdefault(definition.section, []).append(definition)
        self.validate()

    def validate(self) -> None:
        """Fail fast if the registry would ship a decorative live control."""
        errors: List[str] = []
        seen: set = set()
        for definition in self._definitions:
            if definition.key in seen:
                errors.append(f"duplicate key: {definition.key}")
            seen.add(definition.key)
            if definition.category not in self._category_ids:
                errors.append(f"{definition.key}: unknown category {definition.category}")
            if definition.section not in SECTION_IDS:
                errors.append(f"{definition.key}: unknown section {definition.section}")
            if not definition.allowed_scopes:
                errors.append(f"{definition.key}: no allowed scopes")
            if definition.required_permission not in KNOWN_PERMISSIONS:
                errors.append(f"{definition.key}: unknown permission {definition.required_permission}")
            if definition.status is SettingStatus.LIVE and not definition.enforced_by:
                errors.append(f"{definition.key}: live without enforced_by")
            if definition.status is SettingStatus.LIVE and definition.key not in ENFORCED_BY:
                errors.append(f"{definition.key}: live but not in ENFORCED_BY")
            if definition.status is SettingStatus.ACTION and not definition.action_id:
                errors.append(f"{definition.key}: action without action_id")
        missing_sections = [sid for sid in SECTION_IDS if not self._by_section.get(sid)]
        if missing_sections:
            errors.append(f"sections without definitions: {missing_sections}")
        if errors:
            raise ValueError("Invalid settings registry:\n" + "\n".join(errors))

    def get(self, key: str) -> Optional[SettingDefinition]:
        return self._by_key.get(key)

    def require(self, key: str) -> SettingDefinition:
        definition = self.get(key)
        if definition is None:
            raise KeyError(f"Unknown setting key: {key}")
        return definition

    def all(self) -> Tuple[SettingDefinition, ...]:
        return self._definitions

    def categories(self) -> Tuple[Dict[str, Any], ...]:
        return self._categories

    def by_category(self, category: str) -> List[SettingDefinition]:
        return list(self._by_category.get(category, []))

    def by_section(self, section_id: str) -> List[SettingDefinition]:
        return list(self._by_section.get(section_id, []))

    def live_keys(self) -> List[str]:
        return [d.key for d in self._definitions if d.status is SettingStatus.LIVE]

    def public_catalog(self) -> Dict[str, Any]:
        sections = []
        for section in SECTIONS:
            section_id = str(section["id"])
            section_defs = self.by_section(section_id)
            sections.append(
                {
                    **section,
                    "categories": [
                        category
                        for category in CATEGORY_TO_SECTION
                        if CATEGORY_TO_SECTION[category] == section_id
                    ],
                    "setting_count": len(section_defs),
                    "live_count": sum(1 for d in section_defs if d.status is SettingStatus.LIVE),
                    "coming_soon_count": sum(
                        1 for d in section_defs if d.status is SettingStatus.COMING_SOON
                    ),
                    "hidden_count": sum(1 for d in section_defs if d.status is SettingStatus.HIDDEN),
                    "action_count": sum(1 for d in section_defs if d.status is SettingStatus.ACTION),
                }
            )
        return {
            "sections": sections,
            "categories": [
                {
                    **category,
                    "section": CATEGORY_TO_SECTION.get(str(category["id"]), "advanced_danger"),
                }
                for category in self._categories
            ],
            # Hidden definitions are implementation details, not controls.  The
            # per-section hidden_count still reports them for internal audits.
            "settings": [
                definition.to_public_dict()
                for definition in self._definitions
                if definition.status is not SettingStatus.HIDDEN
            ],
            "counts": self.counts(),
        }

    def counts(self) -> Dict[str, int]:
        values = {status.value: 0 for status in SettingStatus}
        for definition in self._definitions:
            values[definition.status.value] += 1
        values["total"] = len(self._definitions)
        values["categories"] = len(self._categories)
        values["sections"] = len(SECTIONS)
        return values

    def coverage_report(self) -> Dict[str, Any]:
        live = [d.key for d in self._definitions if d.status is SettingStatus.LIVE]
        coming_soon = [d.key for d in self._definitions if d.status is SettingStatus.COMING_SOON]
        hidden = [d.key for d in self._definitions if d.status is SettingStatus.HIDDEN]
        actions = [d.key for d in self._definitions if d.status is SettingStatus.ACTION]
        categories_without_live = [
            str(category["id"])
            for category in self._categories
            if not any(d.status is SettingStatus.LIVE for d in self.by_category(str(category["id"])))
        ]
        return {
            "counts": self.counts(),
            "live_keys": live,
            "coming_soon_keys": coming_soon,
            "hidden_keys": hidden,
            "action_keys": actions,
            "categories_without_live": categories_without_live,
            "enforced_by_count": sum(1 for d in self._definitions if d.enforced_by),
            "secret_keys": [d.key for d in self._definitions if d.secret],
            "sensitive_text_keys": [d.key for d in self._definitions if d.sensitive and not d.secret],
            "requires_restart_keys": [d.key for d in self._definitions if d.requires_restart],
            "plan_gated_keys": [d.key for d in self._definitions if d.plan_gate],
        }

    @staticmethod
    def verify_enforcer_symbol(spec: str) -> Tuple[bool, str]:
        """Verify that every module:symbol target in `enforced_by` exists in the repo."""
        import importlib
        import os

        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        parts = [p.strip() for p in str(spec or "").split(";") if p.strip()]
        if not parts:
            return False, "empty enforcer spec"
        for target in parts:
            file_part, sep, sym_part = target.partition(":")
            file_part = file_part.strip()
            sym_part = sym_part.strip()
            full_path = os.path.join(repo_root, file_part)
            if file_part.endswith(".js"):
                if not os.path.isfile(full_path):
                    return False, f"missing JS file: {file_part}"
                if sym_part:
                    with open(full_path, "r", encoding="utf-8", errors="replace") as handle:
                        src = handle.read()
                    if sym_part not in src:
                        return False, f"missing JS symbol {sym_part} in {file_part}"
                continue
            if file_part.endswith(".py"):
                if not os.path.isfile(full_path):
                    return False, f"missing Python file: {file_part}"
                if sym_part and " " not in sym_part and "/" not in sym_part:
                    mod_name = file_part[:-3].replace("/", ".")
                    try:
                        obj: Any = importlib.import_module(mod_name)
                        for attr in sym_part.split("."):
                            obj = getattr(obj, attr)
                    except Exception as exc:
                        return False, f"unresolvable symbol {file_part}:{sym_part} ({type(exc).__name__})"
                continue
        return True, "ok"

    def enforcement_report(self, verify_symbols: bool = True) -> Dict[str, Any]:
        """Walk every registry definition and return full area/category coverage counts & matrix."""
        entries: List[Dict[str, Any]] = []
        broken: List[Dict[str, str]] = []
        not_applied_items: List[Dict[str, Any]] = []
        enforced_count = 0
        enforced_tested_count = 0
        wired_not_tested_count = 0
        not_applied_count = 0
        action_count = 0
        hidden_count = 0
        locked_platform_count = 0
        bucket_keys = (
            "total",
            "enforced",
            "enforced_tested",
            "wired_not_tested",
            "not_applied",
            "action",
            "hidden",
            "locked_by_platform",
        )
        by_section: Dict[str, Dict[str, int]] = {}
        by_category: Dict[str, Dict[str, int]] = {}
        waiting_totals: Dict[str, int] = {}

        for d in self._definitions:
            sec_bucket = by_section.setdefault(d.section, {key: 0 for key in bucket_keys})
            cat_bucket = by_category.setdefault(d.category, {key: 0 for key in bucket_keys})
            sec_bucket["total"] += 1
            cat_bucket["total"] += 1
            cls_status = enforcement_status(
                d.key,
                enforced_by=d.enforced_by,
                locked_by_platform=d.locked_by_platform,
                status=d.status.value,
            )
            behavior_test = behavior_test_for(d.key) if cls_status in ("ENFORCED_TESTED", "WIRED_NOT_TESTED") else ""

            if cls_status == "LOCKED_BY_PLATFORM":
                locked_platform_count += 1
                enforced_count += 1
                sec_bucket["locked_by_platform"] += 1
                cat_bucket["locked_by_platform"] += 1
                sec_bucket["enforced"] += 1
                cat_bucket["enforced"] += 1
                if verify_symbols and d.enforced_by:
                    ok, detail = self.verify_enforcer_symbol(d.enforced_by)
                    if not ok:
                        broken.append({"key": d.key, "enforced_by": d.enforced_by, "error": detail})
            elif cls_status == "ACTION":
                action_count += 1
                sec_bucket["action"] += 1
                cat_bucket["action"] += 1
            elif cls_status == "HIDDEN":
                hidden_count += 1
                sec_bucket["hidden"] += 1
                cat_bucket["hidden"] += 1
            elif cls_status in ("ENFORCED_TESTED", "WIRED_NOT_TESTED"):
                enforced_count += 1
                sec_bucket["enforced"] += 1
                cat_bucket["enforced"] += 1
                if cls_status == "ENFORCED_TESTED":
                    enforced_tested_count += 1
                    sec_bucket["enforced_tested"] += 1
                    cat_bucket["enforced_tested"] += 1
                else:
                    wired_not_tested_count += 1
                    sec_bucket["wired_not_tested"] += 1
                    cat_bucket["wired_not_tested"] += 1
                if verify_symbols:
                    ok, detail = self.verify_enforcer_symbol(d.enforced_by)
                    if not ok:
                        broken.append({"key": d.key, "enforced_by": d.enforced_by, "error": detail})
            else:
                not_applied_count += 1
                sec_bucket["not_applied"] += 1
                cat_bucket["not_applied"] += 1
                if d.waiting_on_prompt:
                    waiting_totals[d.waiting_on_prompt] = waiting_totals.get(d.waiting_on_prompt, 0) + 1
                not_applied_items.append({
                    "key": d.key,
                    "label": d.label,
                    "section": d.section,
                    "category": d.category,
                    "waiting_on_prompt": d.waiting_on_prompt,
                    "waiting_reason": d.waiting_reason,
                })
            entries.append({
                "key": d.key,
                "section": d.section,
                "category": d.category,
                "status": cls_status,
                "behavior_tested": bool(behavior_test),
                "behavior_test": behavior_test,
                "enforced_by": d.enforced_by,
                "waiting_on_prompt": d.waiting_on_prompt,
                "waiting_reason": d.waiting_reason,
            })

        return {
            "total": len(self._definitions),
            "enforced": enforced_count,
            "enforced_tested": enforced_tested_count,
            "wired_not_tested": wired_not_tested_count,
            "not_applied": not_applied_count,
            "action": action_count,
            "hidden": hidden_count,
            "locked_by_platform": locked_platform_count,
            "not_applied_baseline_max": NOT_APPLIED_BASELINE_MAX,
            "waiting_on_prompt_counts": waiting_totals,
            "by_section": by_section,
            "by_category": by_category,
            "not_applied_items": not_applied_items,
            "summary": {
                "total_count": len(self._definitions),
                "enforced_count": enforced_count,
                "enforced_tested_count": enforced_tested_count,
                "wired_not_tested_count": wired_not_tested_count,
                "not_applied_count": not_applied_count,
                "action_count": action_count,
                "hidden_count": hidden_count,
                "locked_by_platform_count": locked_platform_count,
                "broken": broken,
            },
            "entries": entries,
        }


settings_registry = SettingsRegistry()
