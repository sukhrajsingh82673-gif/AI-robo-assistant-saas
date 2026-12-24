"""Honest enforcement labels backed by registered behaviour tests.

A live setting may name an enforcer symbol in the code, but that only proves
the code path exists.  Settings earn the "Enforced (tested)" label only when a
behaviour test is registered here for that exact registry key.
"""

from __future__ import annotations

from typing import Any, Dict

BEHAVIOUR_TESTED_BY: Dict[str, str] = {
    "ai_max_output_tokens_summarising": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_c4_summarising_max_output_tokens_and_provider_test"
    ),
    "usage_daily_tokens_cap_department": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_c5_department_daily_token_cap_stops_and_downgrades"
    ),
    "usage_token_cap_action": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_c5_department_daily_token_cap_stops_and_downgrades"
    ),
    "agent_disabled_types": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_c6_disable_agent_type_refuses_with_setting_disabled"
    ),
    "agent_behavior_preset": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_c7_parallelism_preset_low_vs_high_measured_concurrency"
    ),
    "wf_max_concurrent_agents": (
        "tests/test_prompt03b_settings_repairs_and_control.py::"
        "test_a1_blocker2_and_b3_monotonic_company_caps"
    ),
    "coworker_enabled": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_s4_coworker_disable_and_storage_upload_limit"
    ),
    "files_max_upload_mb": (
        "tests/test_prompt03_settings_control_centre.py::"
        "test_s4_coworker_disable_and_storage_upload_limit"
    ),
    "ai_prompt_injection_guard": (
        "tests/test_prompt03b_settings_repairs_and_control.py::"
        "test_c_newly_wired_enforcers_and_coverage_ratchet"
    ),
    "cost_global_budget_monthly": (
        "tests/test_settings_enterprise_qualification.py::"
        "test_gate_g10_cost_spend_governors"
    ),
    "ai_model_cost_mode": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_03_d3_free_only_guard_property_across_many_fallback_lists"
    ),
    "ai_tenant_data_class": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_05_d6_real_tenant_free_model_refused_and_logged_to_evidence_ledger"
    ),
    "ai_model_summarising": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output"
    ),
    "ai_thinking_budget_planning": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output"
    ),
    "ai_openrouter_http_referer": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output"
    ),
    "ai_openrouter_x_title": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_06_d7_l3_l6_summarising_model_thinking_evals_and_typed_output"
    ),
    "ai_openrouter_rpm_limit": (
        "tests/test_prompt04_llm_gateway.py::"
        "test_08_d5_rate_limiter_25_requests_20_sent_5_queued_and_drained_by_tick"
    ),
    "training_programmes_enabled": (
        "tests/test_prompt05_adversarial.py::"
        "test_b7_five_settings_enforced_and_sandbox_never_faked"
    ),
    "training_cadence": (
        "tests/test_prompt05_adversarial.py::"
        "test_b7_five_settings_enforced_and_sandbox_never_faked"
    ),
    "tools_authority_ceiling": (
        "tests/test_prompt05_adversarial.py::"
        "test_b7_five_settings_enforced_and_sandbox_never_faked"
    ),
    "tool_allow_network_egress": (
        "tests/test_prompt05_adversarial.py::"
        "test_b7_five_settings_enforced_and_sandbox_never_faked"
    ),
    "tools_sandboxed_exec": (
        "tests/test_prompt05_adversarial.py::"
        "test_b7_five_settings_enforced_and_sandbox_never_faked"
    ),
    "org_evolve_rpm_limit": (
        "tests/test_prompt05_adversarial.py::"
        "test_b2_evolve_propose_only_owner_approval_and_workflow_reserved_guard"
    ),
    "org_max_extra_departments": (
        "tests/test_prompt05_adversarial.py::"
        "test_b3_prompt_injection_and_100_dept_cap"
    ),
    "org_auto_enqueue_tailoring": (
        "tests/test_prompt05_adversarial.py::"
        "test_b5_registration_fast_without_model_call_and_build_status"
    ),
    "coworker_cap_browser": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_01_f1_no_node_connected_reports_blocked_no_node"
    ),
    "coworker_cap_terminal": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover"
    ),
    "coworker_cap_github": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover"
    ),
    "coworker_human_takeover_triggers": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover"
    ),
    "term_allowed_command_prefixes": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover"
    ),
    "term_denied_command_prefixes": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_05_f5_policy_blocks_disallowed_cmd_outside_delete_github_main_and_takeover"
    ),
    "self_improvement_enabled": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_07_f12_improvement_loop_honest_without_model_and_drops_empty_evidence"
    ),
    "self_improvement_repo": (
        "tests/test_prompt06_coworker_computer.py::"
        "test_07_f12_improvement_loop_honest_without_model_and_drops_empty_evidence"
    ),
    "coworker_workspace_dir": (
        "tests/test_prompt06_adversarial.py::"
        "test_05_five_new_settings_canary_secret_and_improvement_loop"
    ),
    "coworker_github_allowed_repos": (
        "tests/test_prompt06_adversarial.py::"
        "test_05_five_new_settings_canary_secret_and_improvement_loop"
    ),
    "coworker_github_token_ref": (
        "tests/test_prompt06_adversarial.py::"
        "test_05_five_new_settings_canary_secret_and_improvement_loop"
    ),
    "coworker_github_token": (
        "tests/test_prompt06_adversarial.py::"
        "test_05_five_new_settings_canary_secret_and_improvement_loop"
    ),
    "coworker_allowed_websites": (
        "tests/test_prompt06_adversarial.py::"
        "test_10_browser_url_policy_all_actions_and_redirects"
    ),
    "coworker_screenshot_retention_days": (
        "tests/test_prompt06_adversarial.py::"
        "test_13_screenshot_masking_and_records_evidence_storage"
    ),
    "coworker_allowed_apps": (
        "tests/test_prompt06_adversarial.py::"
        "test_18_desktop_install_approval_binding"
    ),
}

LABEL_BY_STATUS: Dict[str, str] = {
    "ENFORCED_TESTED": "Enforced (tested)",
    "WIRED_NOT_TESTED": "Wired, not yet tested",
    "NOT_APPLIED": "Not applied yet",
    "ACTION": "Action",
    "HIDDEN": "Hidden",
    "LOCKED_BY_PLATFORM": "Locked by platform",
}


def behavior_test_for(key: str) -> str:
    return BEHAVIOUR_TESTED_BY.get(key, "")


def is_behavior_tested(key: str) -> bool:
    return key in BEHAVIOUR_TESTED_BY


def enforcement_status(
    key: str,
    *,
    enforced_by: Any,
    locked_by_platform: bool,
    status: str,
) -> str:
    if locked_by_platform:
        return "LOCKED_BY_PLATFORM"
    if status == "action":
        return "ACTION"
    if status == "hidden":
        return "HIDDEN"
    if enforced_by:
        return "ENFORCED_TESTED" if is_behavior_tested(key) else "WIRED_NOT_TESTED"
    return "NOT_APPLIED"


def badge_label(status_value: str) -> str:
    return LABEL_BY_STATUS.get(str(status_value or ""), "Not applied yet")
