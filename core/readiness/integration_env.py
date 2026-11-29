"""
Step 10B Integration Environment Validator & Multi-Tenant Bootstrapper.
Validates pinned Compose topologies (main cell + separate status cell), zero plaintext
secrets, and seeds dedicated test tenants with all platform feature flags ON.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import re
from typing import Any, Dict, List

import yaml

from core.authority.budget_guard import spend_budget_guard
from core.billing.cost_caps import CostCapManager
from core.flags.openfeature_provider import EvaluationContext, OpenFeatureProvider
from core.posthog_analytics import posthog_analytics

PLATFORM_FEATURE_FLAGS: List[str] = [
    "adaptive_evolution_loop",
    "agent_factory_v2",
    "temporal_durable_workflows",
    "langgraph_cyclic_runtime",
    "governed_mcp_tools",
    "browser_worker_pool",
    "host_agent_grants",
    "industry_t2_overlays",
    "jurisdiction_packs",
    "marketplace_sandbox",
    "public_api_v9",
    "webhook_delivery",
    "cost_cap_auto_halt",
]

PLAINTEXT_SECRET_KEY_RE = re.compile(
    r"^\s*([A-Z0-9_]*(?:PASSWORD|PWD|SECRET|API_KEY|TOKEN|MASTER_KEY)[A-Z0-9_]*)\s*=\s*(.+)$",
    re.IGNORECASE,
)
SECRET_KEY_NAME_RE = re.compile(
    r"(?:PASSWORD|PWD|SECRET|API_KEY|TOKEN|MASTER_KEY)", re.IGNORECASE
)
URI_CREDENTIAL_RE = re.compile(r"://[^:/@\s]+:([^@\s$][^@\s]*)@")


def _iter_env_items(raw_env: Any):
    if isinstance(raw_env, dict):
        for k, v in raw_env.items():
            yield str(k), "" if v is None else str(v)
    elif isinstance(raw_env, list):
        for entry in raw_env:
            s = str(entry)
            if "=" in s:
                k, v = s.split("=", 1)
                yield k.strip(), v.strip()


def _is_env_substitution(val: str) -> bool:
    return bool(val) and val.startswith("${") and val.endswith("}")


def _check_compose_images_and_secrets(
    compose_data: Dict[str, Any],
    label: str,
    compose_dir: pathlib.Path | None = None,
) -> Dict[str, Any]:
    services = compose_data.get("services") or {}
    unpinned: List[str] = []
    secret_leaks: List[str] = []
    broken_mounts: List[str] = []

    for svc_name, svc_cfg in services.items():
        if not isinstance(svc_cfg, dict):
            continue
        image = str(svc_cfg.get("image") or "")
        if not image or ":latest" in image or (":" not in image and "@" not in image):
            unpinned.append(f"{label}:{svc_name}:{image or '<missing>'}")
        for key, val in _iter_env_items(svc_cfg.get("environment")):
            if SECRET_KEY_NAME_RE.search(key):
                if val and not _is_env_substitution(val):
                    secret_leaks.append(f"{label}:{svc_name}:{key}")
            uri_match = URI_CREDENTIAL_RE.search(val)
            if uri_match:
                pw_part = uri_match.group(1)
                if not _is_env_substitution(pw_part):
                    secret_leaks.append(f"{label}:{svc_name}:{key}:uri_password")
        if compose_dir is not None:
            for vol in svc_cfg.get("volumes") or []:
                vol_str = str(vol)
                if ":" in vol_str:
                    src = vol_str.split(":", 1)[0].strip()
                    if src.startswith(".") or "/" in src:
                        # Local relative bind-mount paths start with '.' or '..'
                        if src.startswith("."):
                            src_path = (compose_dir / src).resolve()
                            if not src_path.exists():
                                broken_mounts.append(f"{label}:{svc_name}:{src}")

    return {
        "services": sorted(services.keys()),
        "unpinned_images": unpinned,
        "secret_leaks": secret_leaks,
        "broken_mounts": broken_mounts,
    }


def validate_integration_compose(repo_root: pathlib.Path) -> Dict[str, Any]:
    main_path = repo_root / "docker" / "docker-compose.integration.yml"
    status_path = repo_root / "docker" / "status" / "docker-compose.status-cell.yml"
    errors: List[str] = []

    if not main_path.exists():
        errors.append(f"Missing integration compose file: {main_path}")
        main_info = {"services": [], "unpinned_images": [], "secret_leaks": [], "broken_mounts": []}
    else:
        main_yaml = yaml.safe_load(main_path.read_text(encoding="utf-8")) or {}
        main_info = _check_compose_images_and_secrets(main_yaml, "integration", main_path.parent)

    if not status_path.exists():
        errors.append(f"Missing separate status cell compose file: {status_path}")
        status_info = {"services": [], "unpinned_images": [], "secret_leaks": [], "broken_mounts": []}
    else:
        status_yaml = yaml.safe_load(status_path.read_text(encoding="utf-8")) or {}
        status_info = _check_compose_images_and_secrets(status_yaml, "status-cell", status_path.parent)

    all_unpinned = main_info["unpinned_images"] + status_info["unpinned_images"]
    all_leaks = main_info["secret_leaks"] + status_info["secret_leaks"]
    all_broken_mounts = main_info["broken_mounts"] + status_info["broken_mounts"]
    if all_unpinned:
        errors.append(f"Unpinned container images: {all_unpinned}")
    if all_leaks:
        errors.append(f"Plaintext secret literals detected: {all_leaks}")
    if all_broken_mounts:
        errors.append(f"Broken bind-mount paths detected: {all_broken_mounts}")

    return {
        "status": "PASS" if not errors else "FAIL",
        "services": main_info["services"],
        "status_cell_services": status_info["services"],
        "unpinned_images": all_unpinned,
        "secret_leaks": all_leaks,
        "errors": errors,
        "compose_sha256": hashlib.sha256(main_path.read_bytes()).hexdigest()
        if main_path.exists()
        else None,
    }


INTEGRATION_TENANTS: Dict[str, str] = {
    "ten_int_alpha": "comp_int_alpha",
    "ten_int_beta": "comp_int_beta",
    "ten_canary": "comp_int_canary",
}
_BOOTSTRAP_STATE: Dict[str, Any] = {"done": False}


def bootstrap_integration_tenants() -> Dict[str, Any]:
    """Configures dedicated test tenants with all feature flags ON and spend caps.

    Each API/worker process calls this on startup in ``APP_ENV=integration`` so
    the singleton analytics provider and the durable spend-budget guard receive
    the integration flags/caps. The durable budgets live in PostgreSQL; the
    flag evaluation state is process-local by design and is rehydrated by every
    process rather than relying on a one-shot sidecar.
    """
    tenants = list(INTEGRATION_TENANTS)
    provider = OpenFeatureProvider()
    caps = CostCapManager()
    spend_cap_cents = int(os.environ.get("ZONATA_MODEL_MONTHLY_SPEND_CAP_CENTS", "50000"))

    flags_by_tenant: Dict[str, Dict[str, bool]] = {}
    budget_errors: List[str] = []
    for tid, company_id in INTEGRATION_TENANTS.items():
        caps.set_caps(tenant_id=tid, hard_cap_cents=spend_cap_cents)
        try:
            spend_budget_guard.set_budget(
                tenant_id=tid,
                company_id=company_id,
                category="OPERATING",
                allocated_minor_units=spend_cap_cents,
            )
        except Exception as exc:  # pragma: no cover - requires live DB
            budget_errors.append(f"{tid}:{type(exc).__name__}")

        tenant_flags: Dict[str, bool] = {}
        ctx = EvaluationContext(targeting_key=tid, attributes={"environment": "integration"})
        for flag_key in PLATFORM_FEATURE_FLAGS:
            provider.set_tenant_flag(flag_key, tid, True, operator_id="step10_bootstrap")
            posthog_analytics.set_tenant_flag_override(tid, flag_key, True)
            tenant_flags[flag_key] = provider.get_boolean_value(flag_key, False, context=ctx)
        flags_by_tenant[tid] = tenant_flags

    return {
        "region_cell": os.environ.get("ZONATA_REGION_CELL", "eu-central-1"),
        "model_provider": os.environ.get("ZONATA_MODEL_PROVIDER", "anthropic"),
        "api_key_configured": bool(
            os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY")
        ),
        "spend_cap_cents": spend_cap_cents,
        "tenants": tenants,
        "companies": dict(INTEGRATION_TENANTS),
        "feature_flags_by_tenant": flags_by_tenant,
        "flag_count": len(PLATFORM_FEATURE_FLAGS),
        "durable_budget_errors": budget_errors,
    }


def ensure_integration_bootstrap() -> Dict[str, Any] | None:
    """Idempotently apply integration flags/caps in the current process.

    Returns ``None`` outside the integration environment. Callers should invoke
    this after database readiness and before serving work.
    """
    env = (os.environ.get("APP_ENV") or os.environ.get("ZONATA_ENV") or "").lower()
    if env != "integration" or _BOOTSTRAP_STATE["done"]:
        return None
    result = bootstrap_integration_tenants()
    _BOOTSTRAP_STATE["done"] = True
    return result
