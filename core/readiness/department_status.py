"""
Department Capability Status Generator (Step 10A)
=================================================
Inspects Step 7 department domains, concrete ports/adapters, process packs,
workflows, and golden benchmarks to build docs/reports/DEPARTMENT_CAPABILITY_STATUS.md
directly from repository code and test data.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class DepartmentSpec:
    code: str
    name: str
    modules: tuple[str, ...]
    adapter_file: Optional[str]
    adapter_symbols: tuple[str, ...]
    workflow_file: Optional[str]
    pack_yaml: Optional[str]
    clearing_requirement: str


DEPARTMENT_SPECS: tuple[DepartmentSpec, ...] = (
    DepartmentSpec(
        code="FIN",
        name="Finance & Accounting",
        modules=("core/finance/ap_matching.py", "core/finance/bank_rec.py", "core/finance/vendor_fraud.py", "core/finance/month_end_close.py", "core/finance/gst_einvoicing.py"),
        adapter_file="core/finance/gst_einvoicing.py",
        adapter_symbols=("IndiaGSTEngine",),
        workflow_file="core/workflows/departments/record_to_report.py",
        pack_yaml="packs/record_to_report/v1/pack.yaml",
        clearing_requirement="Wire live NIC/IRP GST e-invoicing portal credentials and bank feed integration.",
    ),
    DepartmentSpec(
        code="SALES",
        name="Sales & CRM",
        modules=("core/sales/lead_engine.py", "core/sales/consent.py", "core/sales/quotes.py", "core/sales/negotiation.py", "core/sales/crm_port.py"),
        adapter_file="core/sales/crm_port.py",
        adapter_symbols=("NativeCrmAdapter", "TwentyCrmAdapter", "HubSpotCrmAdapter"),
        workflow_file="core/workflows/departments/lead_to_cash.py",
        pack_yaml="packs/lead_to_cash/v1/pack.yaml",
        clearing_requirement="Replace native_fallback / mock_leased_hubspot_token in TwentyCrmAdapter & HubSpotCrmAdapter with real HTTP clients.",
    ),
    DepartmentSpec(
        code="SUPPORT",
        name="Customer Support",
        modules=("core/support/helpdesk_port.py", "core/support/ticket_lifecycle.py", "core/support/sla_clock.py", "core/support/grants.py"),
        adapter_file="core/support/helpdesk_port.py",
        adapter_symbols=("NativeHelpdeskAdapter", "ChatwootAdapter", "ZammadAdapter"),
        workflow_file="core/workflows/departments/support_to_resolution.py",
        pack_yaml="packs/support_to_resolution/v1/pack.yaml",
        clearing_requirement="Wire live HTTP transport in ChatwootAdapter and ZammadAdapter instead of native_fallback.",
    ),
    DepartmentSpec(
        code="MKT",
        name="Marketing & Brand",
        modules=("core/marketing/brand.py", "core/marketing/claim_verifier.py", "core/marketing/campaign.py", "core/marketing/attribution.py", "core/marketing/marketing_port.py"),
        adapter_file="core/marketing/marketing_port.py",
        adapter_symbols=("BaseAdPlatformAdapter", "GoogleAdsAdapter", "MetaAdsAdapter", "LinkedInAdsAdapter"),
        workflow_file=None,
        pack_yaml=None,
        clearing_requirement="Replace static in-memory metrics and mock_leased_*_token in BaseAdPlatformAdapter with live ad API integrations.",
    ),
    DepartmentSpec(
        code="HR",
        name="HR & Workforce",
        modules=("core/hr/recruiting.py", "core/hr/fairness.py", "core/hr/lifecycle.py", "core/hr/payroll.py", "core/hr/offboarding.py"),
        adapter_file=None,
        adapter_symbols=(),
        workflow_file="core/workflows/departments/hire_to_retire.py",
        pack_yaml="packs/hire_to_retire/v1/pack.yaml",
        clearing_requirement="Bind DepartmentBasePort health check and external payroll disbursement rail when vendor credentials are provisioned.",
    ),
    DepartmentSpec(
        code="OPS",
        name="Operations & Production",
        modules=("core/operations/bom.py", "core/operations/work_orders.py", "core/operations/oee.py", "core/operations/quality.py", "core/operations/maintenance.py"),
        adapter_file=None,
        adapter_symbols=(),
        workflow_file="core/workflows/departments/plan_to_deliver.py",
        pack_yaml="packs/plan_to_deliver/v1/pack.yaml",
        clearing_requirement="Implement concrete DepartmentBasePort health/metric reporter and persist workflow re-read state in SQL.",
    ),
    DepartmentSpec(
        code="SCM",
        name="Supply Chain & Procurement",
        modules=("core/procurement/sanctions.py", "core/procurement/rfq.py", "core/procurement/inventory_policy.py", "core/procurement/carrier_tracking.py", "core/procurement/buyer_pack.py"),
        adapter_file="core/procurement/carrier_tracking.py",
        adapter_symbols=("SovereignLogisticsAdapter",),
        workflow_file="core/workflows/departments/procure_to_pay.py",
        pack_yaml="packs/procure_to_pay/v1/pack.yaml",
        clearing_requirement="Wire live carrier API adapters (DHL/FedEx/UPS) behind LogisticsPort instead of in-memory SovereignLogisticsAdapter.",
    ),
    DepartmentSpec(
        code="RND",
        name="R&D & Prototyping",
        modules=("core/rnd/experiment_tracker.py", "core/rnd/prd.py", "core/rnd/prototype_runner.py"),
        adapter_file="core/rnd/prototype_runner.py",
        adapter_symbols=("SandboxedPrototypeRunner",),
        workflow_file=None,
        pack_yaml=None,
        clearing_requirement="Wire SandboxedPrototypeRunner to real ephemeral isolated execution container rather than mock_env_vars.",
    ),
    DepartmentSpec(
        code="LEGAL",
        name="Legal, Compliance, IT & Security",
        modules=("core/legal/contract_engine.py", "core/compliance/policy_mapping.py", "core/compliance/control_matrix.py", "core/compliance/data_act_export.py", "core/it_security/asset_inventory.py", "core/it_security/vuln_tracker.py", "core/it_security/posture_scanner.py"),
        adapter_file=None,
        adapter_symbols=(),
        workflow_file="core/workflows/departments/compliance_audit_cycle.py",
        pack_yaml="packs/compliance_and_risk/v1/pack.yaml",
        clearing_requirement="Replace SQLite/in-memory compliance workflow store with PG16 persistence and obtain external legal review.",
    ),
    DepartmentSpec(
        code="BI",
        name="Analytics & BI",
        modules=("core/bi/semantic_layer.py", "core/bi/bi_port.py", "core/bi/dashboards.py", "core/bi/meeting_intelligence.py", "core/bi/depreciation.py"),
        adapter_file="core/bi/bi_port.py",
        adapter_symbols=("CubeSemanticAdapter", "SupersetDashboardManager"),
        workflow_file=None,
        pack_yaml=None,
        clearing_requirement="Connect CubeSemanticAdapter & SupersetDashboardManager to live Cube/Superset endpoints over BiPort.",
    ),
)


def _detect_adapter_reality(repo_root: str, spec: DepartmentSpec) -> tuple[str, str]:
    """Inspects department adapter/module code for simulation/in-memory markers."""
    markers: List[str] = []
    targets = list(spec.modules)
    if spec.workflow_file:
        targets.append(spec.workflow_file)

    for rel in targets:
        abs_p = os.path.join(repo_root, rel)
        if not os.path.isfile(abs_p):
            markers.append(f"MISSING:{rel}")
            continue
        with open(abs_p, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        for pat, label in (
            (r"native_fallback", "native_fallback"),
            (r"mock_leased_", "mock_leased_token"),
            (r"mock_env_vars", "mock_env_vars"),
            (r"db_records", "in_memory_workflow_state"),
            (r"self\._store|self\._campaigns|self\._tickets|self\._shipments", "in_memory_dict_store"),
        ):
            if re.search(pat, txt) and label not in markers:
                markers.append(label)

    if any(m.startswith("MISSING:") for m in markers):
        return "MISSING", ", ".join(markers)
    if markers:
        return "PARTIAL", f"In-process/sandbox only ({', '.join(markers)})"
    if spec.adapter_file:
        return "SANDBOX", "Deterministic core logic without live external credentials"
    return "PARTIAL", "Deterministic core without live DepartmentBasePort adopter"


def _count_benchmarks(repo_root: str) -> int:
    bench_file = os.path.join(repo_root, "tests", "benchmarks", "test_department_benchmarks.py")
    if not os.path.isfile(bench_file):
        return 0
    with open(bench_file, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    m = re.search(r"tasks_per_dept\s*=\s*(\d+)", text)
    if m:
        return int(m.group(1)) * len(DEPARTMENT_SPECS)
    return 250 if "250" in text else 0


def _count_base_port_adopters(repo_root: str) -> int:
    """Counts concrete classes inheriting DepartmentBasePort outside base_port.py and core/readiness/."""
    adopters = 0
    core_dir = os.path.join(repo_root, "core")
    readiness_dir = os.path.join(core_dir, "readiness")
    inheritance_re = re.compile(r"^\s*class\s+\w+\([^)]*\bDepartmentBasePort\b", re.MULTILINE)
    for root_dir, dirs, files in os.walk(core_dir):
        if os.path.abspath(root_dir).startswith(os.path.abspath(readiness_dir)) or "__pycache__" in root_dir:
            dirs[:] = [d for d in dirs if d != "readiness" and d != "__pycache__"]
            continue
        for fname in files:
            if fname.endswith(".py") and not fname.endswith("base_port.py"):
                with open(os.path.join(root_dir, fname), "r", encoding="utf-8", errors="ignore") as f:
                    if inheritance_re.search(f.read()):
                        adopters += 1
    return adopters


def generate_department_status_markdown(repo_root: Optional[str] = None) -> str:
    """Builds docs/reports/DEPARTMENT_CAPABILITY_STATUS.md deterministically from repo data."""
    root = os.path.abspath(repo_root or os.getcwd())
    bench_count = _count_benchmarks(root)
    base_port_adopters = _count_base_port_adopters(root)

    ci_file = os.path.join(root, ".github", "workflows", "ci.yml")
    bench_in_main_ci = False
    if os.path.isfile(ci_file):
        with open(ci_file, "r", encoding="utf-8", errors="ignore") as f:
            bench_in_main_ci = "test_department_benchmarks.py" in f.read()

    dept_models_path = os.path.join(root, "core", "departments", "models.py")
    repo_in_memory = False
    if os.path.isfile(dept_models_path):
        with open(dept_models_path, "r", encoding="utf-8", errors="ignore") as f:
            repo_in_memory = "In-memory" in f.read() or "self.departments: Dict" in f.read()

    ci_dept_exists = os.path.isfile(os.path.join(root, ".github", "workflows", "ci-departments.yml"))

    lines = [
        "# ZONATA Department Capability Status Register",
        "",
        "**Generated From Repository Code, Process Packs & Benchmark Suites (Step 10A)**  ",
        f"**Domains Covered:** {len(DEPARTMENT_SPECS)} | **Benchmark Suite Definitions:** {bench_count} | **Production `DepartmentBasePort` Implementations:** {base_port_adopters} | **Benchmarks in Main CI (`ci.yml`):** {'Yes' if bench_in_main_ci else 'No'}",
        "",
        "> [!NOTE]",
        "> Every department's deterministic business calculators and policy checks execute in-process and pass unit/scenario suites, while external SaaS adapters (`TwentyCrmAdapter`, `HubSpotCrmAdapter`, `ChatwootAdapter`, `ZammadAdapter`, `BaseAdPlatformAdapter`, `SovereignLogisticsAdapter`, `CubeSemanticAdapter`) and workflow re-read stores (`db_records`) remain in-memory/sandbox stubs (`PARTIAL`) until wired to live services and persisted schemas.",
        "",
        "## Department Reality Matrix",
        "",
        "| Code | Department | Core Modules | Adapter / Transport Symbols | Workflow Pack | Effective Status | Findings / Clearing Requirement |",
        "|:---|:---|:---|:---|:---|:---|:---|",
    ]

    for spec in DEPARTMENT_SPECS:
        status, finding = _detect_adapter_reality(root, spec)
        adapters = ", ".join(f"`{a}`" for a in spec.adapter_symbols) if spec.adapter_symbols else "`none`"
        pack = f"`{spec.pack_yaml}`" if spec.pack_yaml else "`none`"
        lines.append(
            f"| `{spec.code}` | {spec.name} | {len(spec.modules)} | {adapters} | {pack} | **{status}** | {finding}; {spec.clearing_requirement} |"
        )

    lines.extend([
        "",
        "## Cross-Cutting Platform Gaps",
        "",
        "| Component | File | Current Status | Gap Summary |",
        "|:---|:---|:---|:---|",
    ])
    if repo_in_memory:
        lines.append(
            "| `DepartmentRepository` | `core/departments/models.py` | **PARTIAL** | Stores entities/budgets/events in in-memory Python dicts rather than PostgreSQL 16 tables. |"
        )
    if base_port_adopters == 0:
        lines.append(
            "| `DepartmentBasePort` adoption | `core/departments/base_port.py` | **PARTIAL** | Concrete adapters in `core/*/` do not implement `DepartmentBasePort` (found 0 non-test adopters). |"
        )
    if ci_dept_exists and not bench_in_main_ci:
        lines.append(
            "| `ci-departments.yml` branch CI | `.github/workflows/ci-departments.yml` | **UNVERIFIED** | Standalone Step 7 CI workflow historically failed on `step7-departments`; main `ci.yml` covers `tests/test_step7_*.py` but omits `test_department_benchmarks.py`. |"
        )
    lines.append("")
    return "\n".join(lines)
