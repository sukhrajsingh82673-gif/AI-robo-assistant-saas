"""
Data-Driven Gap Register Generator (Step 10A.3)
===============================================
Collects every non-live, unverified, draft, partial, blocked, or left-undone item
across repository data sources and builds docs/reports/GAP_REGISTER.md deterministically.

Enforces acceptance invariants:
- Regenerates identically byte-for-byte from underlying data.
- Seeded NOT_CONFIGURED / non-live capabilities appear automatically.
- Any row without a clearing action (or empty category/source) fails generation with GapValidationError.
"""

from __future__ import annotations

import glob
import json
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence


VALID_OWNERS = frozenset({"owner", "expert", "counsel", "vendor", "builder"})

VALID_STATUSES = frozenset({
    "NOT_CONFIGURED",
    "NOT_IMPLEMENTED",
    "UNVERIFIED_ON_REAL_HOST",
    "UNVERIFIED_ON_REAL_DEVICE",
    "DRAFT",
    "UNVERIFIED",
    "PARTIAL",
    "SANDBOX",
    "BLOCKED",
    "MOCK_ONLY",
    "IMPLEMENTED_UNVERIFIED",
    "NOT_READY",
})


class GapValidationError(ValueError):
    """Raised when a GapRow violates Step 10A.3 structural or completeness invariants."""
    pass


@dataclass(frozen=True)
class GapRow:
    item: str
    category: str
    source: str
    status: str
    clearing_action: str
    owner: str
    blocking: bool
    blocking_reason: str
    target_date: str


def validate_gap_rows(rows: Sequence[GapRow]) -> None:
    """Validates every gap row has non-empty item, category, source, clearing action, valid owner/status, and ISO date."""
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    seen_keys = set()
    for row in rows:
        if not row.item or not row.item.strip():
            raise GapValidationError("GapRow item cannot be empty")
        if not row.category or not row.category.strip():
            raise GapValidationError(f"GapRow '{row.item}' category cannot be empty")
        if not row.source or not row.source.strip():
            raise GapValidationError(f"GapRow '{row.item}' source cannot be empty")
        if not row.status or row.status.strip() not in VALID_STATUSES:
            raise GapValidationError(f"Invalid status '{row.status}' on '{row.item}'")
        if not row.clearing_action or not row.clearing_action.strip():
            raise GapValidationError(f"GapRow '{row.item}' has no clearing action")
        if row.owner not in VALID_OWNERS:
            raise GapValidationError(f"Invalid owner '{row.owner}' on '{row.item}'; expected one of {sorted(VALID_OWNERS)}")
        if not isinstance(row.blocking, bool):
            raise GapValidationError(f"GapRow '{row.item}' blocking must be boolean")
        if not row.blocking_reason or not row.blocking_reason.strip():
            raise GapValidationError(f"GapRow '{row.item}' requires blocking_reason")
        if not date_re.match(row.target_date or ""):
            raise GapValidationError(f"Invalid target_date '{row.target_date}' on '{row.item}'")
        key = (row.category, row.item)
        if key in seen_keys:
            raise GapValidationError(f"Duplicate gap row key: {key}")
        seen_keys.add(key)


def _strip_md(cell: str) -> str:
    """Strips markdown backticks and **bold** wrappers while preserving wildcard '*' inside paths/identifiers."""
    text = cell.replace("`", "").strip()
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    return text.strip()


def _escape_md_cell(val: str) -> str:
    """Normalizes newlines and escapes markdown table pipes cleanly."""
    collapsed = " ".join(val.splitlines()).strip()
    return collapsed.replace("|", "\\|")


def _parse_capability_status(cap_path: str) -> List[GapRow]:
    rows: List[GapRow] = []
    if not os.path.isfile(cap_path):
        rows.append(GapRow(
            item="capability:CAPABILITY_STATUS.md",
            category="capability",
            source="docs/reports/CAPABILITY_STATUS.md",
            status="NOT_CONFIGURED",
            clearing_action="Run scripts/reality_probe.py against target runtime to generate capability status.",
            owner="builder",
            blocking=True,
            blocking_reason="Missing runtime capability truth report",
            target_date="2026-12-05",
        ))
        return rows

    with open(cap_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    cap_owner_map = {
        "browser": ("builder", True, "Browser runtime missing real Playwright/browser worker backing", "2026-12-10"),
        "desktop_control": ("builder", False, "Desktop GUI control optional when browser/API cover launch workflows", "2026-12-20"),
        "llm": ("owner", True, "Real model provider API key and spend cap required for live execution", "2026-12-05"),
        "database": ("owner", True, "Production PG16 cluster with active RLS required instead of SQLite/rls_active=false", "2026-12-05"),
        "payments": ("owner", True, "Live billing merchant webhook/API credentials required", "2026-12-12"),
        "secrets": ("owner", True, "Live OpenBao cluster required instead of sandbox_openbao", "2026-12-07"),
        "storage": ("owner", True, "Production S3/SeaweedFS bucket + WORM backup store required", "2026-12-07"),
        "email_out": ("vendor", True, "Production transactional SMTP domain credentials required", "2026-12-10"),
        "email_in": ("vendor", False, "Inbound IMAP optional for initial pilot if upload/API intake is used", "2026-12-20"),
        "calendar": ("vendor", False, "CalDAV optional for initial launch unless calendar SOP enabled", "2026-12-20"),
        "antivirus": ("builder", True, "ClamAV container sidecar required for document upload scanning", "2026-12-07"),
        "text_extraction": ("builder", True, "Apache Tika container sidecar required for document parsing", "2026-12-07"),
        "ocr": ("builder", False, "OCR sidecar required only for scanned-image PDF ingestion", "2026-12-15"),
        "search": ("vendor", False, "External OpenSearch/Qdrant optional when PG FTS serves pilot scale", "2026-12-20"),
        "mcp": ("builder", False, "External MCP server integrations disabled unless customer configured", "2026-12-20"),
        "observability": ("owner", True, "Live OTEL collector endpoint required (otel_verified=false)", "2026-12-08"),
        "workflow_engine": ("owner", True, "Durable Temporal cluster required instead of local embedded_transactional_outbox sandbox", "2026-12-08"),
    }

    for line in lines:
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.split("|")[1:-1]]
        if len(parts) < 8:
            continue
        cap = _strip_md(parts[0])
        if cap.lower() in ("capability", ":---") or cap.startswith("---"):
            continue
        status_raw = _strip_md(parts[1]).upper()
        provider = _strip_md(parts[3])
        sandbox_yes = _strip_md(parts[6]).lower() == "yes"
        details = _strip_md(parts[7])

        needs_gap = status_raw != "OK"
        effective_status = status_raw
        if not needs_gap and (
            '"rls_active": false' in details
            or '"dialect": "sqlite"' in details
            or '"otel_verified": false' in details
            or "sandbox" in provider.lower()
        ):
            needs_gap = True
            effective_status = "UNVERIFIED_ON_REAL_HOST"
        elif not needs_gap and sandbox_yes:
            needs_gap = True
            effective_status = "SANDBOX"

        if not needs_gap:
            continue

        owner, blocking, reason, target_date = cap_owner_map.get(
            cap,
            ("owner", True, f"Capability '{cap}' currently '{effective_status}' ({provider})", "2026-12-15"),
        )
        rows.append(GapRow(
            item=f"capability:{cap}",
            category="capability",
            source="docs/reports/CAPABILITY_STATUS.md",
            status=effective_status if effective_status in VALID_STATUSES else "NOT_CONFIGURED",
            clearing_action=f"Provision and verify live '{cap}' provider in staging/production host and confirm healthy probe ({details or provider}).",
            owner=owner,
            blocking=blocking,
            blocking_reason=reason,
            target_date=target_date,
        ))
    return rows


def _parse_department_status(dept_path: str) -> List[GapRow]:
    rows: List[GapRow] = []
    if not os.path.isfile(dept_path):
        rows.append(GapRow(
            item="department:DEPARTMENT_CAPABILITY_STATUS.md",
            category="department",
            source="docs/reports/STEP7_REPORT.md",
            status="PARTIAL",
            clearing_action="Run scripts/generate_department_status.py to create department capability matrix.",
            owner="builder",
            blocking=True,
            blocking_reason="Missing department capability register",
            target_date="2026-12-01",
        ))
        return rows

    with open(dept_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    for line in lines:
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.split("|")[1:-1]]
        if len(parts) not in (4, 7):
            continue
        first = _strip_md(parts[0])
        if first.lower() in ("code", "component", ":---") or first.startswith("---"):
            continue
        if len(parts) == 7:
            dept_name = _strip_md(parts[1])
            status = _strip_md(parts[5]).upper()
            finding = _strip_md(parts[6])
            if status in ("LIVE", "OK"):
                continue
            rows.append(GapRow(
                item=f"department:{first} ({dept_name})",
                category="department",
                source="docs/reports/DEPARTMENT_CAPABILITY_STATUS.md",
                status=status if status in VALID_STATUSES else "PARTIAL",
                clearing_action=finding or f"Complete live adapters and PG persistence for {dept_name}.",
                owner="vendor" if "credentials" in finding.lower() or "api" in finding.lower() else "builder",
                blocking=(first in ("FIN", "SALES", "SUPPORT", "LEGAL")),
                blocking_reason=f"Core launch department '{first}' currently uses mock/in-memory transport" if first in ("FIN", "SALES", "SUPPORT", "LEGAL") else f"Non-blocking optional depth adapter gap in '{first}'",
                target_date="2026-12-12",
            ))
        else:
            status = _strip_md(parts[2]).upper()
            summary = _strip_md(parts[3])
            if status in ("LIVE", "OK"):
                continue
            rows.append(GapRow(
                item=f"department_platform:{first}",
                category="department",
                source="docs/reports/DEPARTMENT_CAPABILITY_STATUS.md",
                status=status if status in VALID_STATUSES else "PARTIAL",
                clearing_action=f"Resolve '{first}': {summary}",
                owner="builder",
                blocking=(first in ("DepartmentRepository", "ci-departments.yml branch CI")),
                blocking_reason=summary,
                target_date="2026-12-08",
            ))
    return rows


def _parse_industry_overlays(repo_root: str) -> List[GapRow]:
    rows: List[GapRow] = []

    for yaml_path in sorted(glob.glob(os.path.join(repo_root, "packs", "industries", "*", "v1", "pack.yaml"))):
        rel = os.path.relpath(yaml_path, repo_root).replace("\\", "/")
        pack_slug = rel.split("/")[2]
        with open(yaml_path, "r", encoding="utf-8") as f:
            raw = f.read()
        has_review_fields = ("expert_reviews:" in raw) and ("boundary_policies:" in raw)
        if not has_review_fields:
            rows.append(GapRow(
                item=f"industry_pack:{pack_slug}",
                category="industry_overlay",
                source=rel,
                status="PARTIAL",
                clearing_action=f"Add ISIC Rev. 5 crosswalks, calculators, Rule 72 boundaries, and human review metadata to '{rel}'.",
                owner="expert",
                blocking=(pack_slug in ("saas", "clinic", "manufacturing")),
                blocking_reason=f"YAML pack '{pack_slug}' lacks T3 human review and boundary policies",
                target_date="2026-12-15",
            ))

    t2_paths = sorted(glob.glob(os.path.join(repo_root, "packs", "industries", "reference_t2", "*.json")))
    for p in t2_paths:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        iid = data.get("metadata", {}).get("industry_id", os.path.basename(p))
        tier = str(data.get("metadata", {}).get("tier", "T0")).upper()
        reviews = data.get("expert_reviews", [])
        unverified_regs = [r for r in data.get("regulatory_register", []) if str(r.get("status", "")).upper() != "VERIFIED"]
        if tier in ("T0", "T1", "T2") or not reviews or unverified_regs:
            rows.append(GapRow(
                item=f"industry_overlay:{iid} (tier={tier})",
                category="industry_overlay",
                source=os.path.relpath(p, repo_root).replace("\\", "/"),
                status="UNVERIFIED",
                clearing_action=f"Assign named human expert reviewer to complete ExpertReviewProtocol sign-off and verify {len(unverified_regs)} regulatory register entries for {iid}.",
                owner="expert",
                blocking=(iid in ("ind_telecom_software_j62", "ind_discrete_manufacturing_c28", "ind_professional_services_m69")),
                blocking_reason="Overlays at T2 without human expert sign-off cannot be marketed as reviewed (Rule 71/87)",
                target_date="2026-12-18",
            ))

    cov_path = os.path.join(repo_root, "docs", "reports", "INDUSTRY_COVERAGE.md")
    if os.path.isfile(cov_path):
        with open(cov_path, "r", encoding="utf-8") as f:
            t1_count = sum(1 for line in f if "| **T1** |" in line)
        if t1_count > 0:
            rows.append(GapRow(
                item=f"industry_t1_overlays:all_{t1_count}_isic_divisions",
                category="industry_overlay",
                source="docs/reports/INDUSTRY_COVERAGE.md",
                status="UNVERIFIED",
                clearing_action=f"Keep {t1_count} T1 taxonomy overlays restricted to generic workflows until promoted individually to T3/T4 by human domain experts.",
                owner="expert",
                blocking=False,
                blocking_reason="Only launch-selected T2/T3 sectors are offered at initial GA; T1 overlays remain labeled generic taxonomy drafts",
                target_date="2027-01-31",
            ))
    return rows


def _parse_connector_catalog(repo_root: str) -> List[GapRow]:
    rows: List[GapRow] = []

    wave1_files = sorted(glob.glob(os.path.join(repo_root, "core", "connectors", "wave1", "*.py")))
    for wf in wave1_files:
        base = os.path.basename(wf)
        if base in ("__init__.py", "base.py"):
            continue
        slug = base[:-3]
        with open(wf, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if "get_replay_fixture" in txt or "verify_live_configured" in txt:
            rows.append(GapRow(
                item=f"connector_wave1:{slug}",
                category="connector",
                source=f"core/connectors/wave1/{base}",
                status="PARTIAL",
                clearing_action=f"Implement live HTTPS transport & OAuth/token leasing for '{slug}' against sandbox tenant API instead of replay fixtures.",
                owner="vendor",
                blocking=False,
                blocking_reason="Wave 1 ERP connectors are gated as replay/coming-soon until partner tenant credentials are supplied",
                target_date="2026-12-22",
            ))

    legacy_conn_path = os.path.join(repo_root, "core", "connectors.py")
    if os.path.isfile(legacy_conn_path):
        with open(legacy_conn_path, "r", encoding="utf-8", errors="ignore") as f:
            legacy_src = f.read()
        if "PROVIDER_CALL_NOT_IMPLEMENTED" in legacy_src or "ConnectorQualificationStatus.BLOCKED" in legacy_src:
            rows.append(GapRow(
                item="connector_legacy:PaymentGateway/Accounting/HospitalityPMS",
                category="connector",
                source="core/connectors.py",
                status="BLOCKED",
                clearing_action="Configure owner merchant/accounting credentials and implement AccountingConnector.fetch_general_ledger & PaymentGatewayConnector.fetch_settlement_batch.",
                owner="owner",
                blocking=True,
                blocking_reason="Core payment settlement batch and GL fetch wrappers return PROVIDER_CALL_NOT_IMPLEMENTED / BLOCKED",
                target_date="2026-12-12",
            ))

    ent_file = os.path.join(repo_root, "core", "automation_fabric", "enterprise_connectors.py")
    if os.path.isfile(ent_file):
        with open(ent_file, "r", encoding="utf-8") as f:
            ent_src = f.read()
        defs_section = ent_src.split("EnterpriseConnectorHandlers", 1)[0]
        for cid in dict.fromkeys(re.findall(r'connector_id="([^"]+)"', defs_section)):
            rows.append(GapRow(
                item=f"connector_enterprise:{cid}",
                category="connector",
                source="core/automation_fabric/enterprise_connectors.py",
                status="SANDBOX",
                clearing_action=f"Replace simulated handler in EnterpriseConnectorHandlers for '{cid}' with live container/API calls and contract tests.",
                owner="builder",
                blocking=(cid in ("conn_litellm_gateway", "conn_apache_tika_ocr", "conn_openfeature_flags")),
                blocking_reason=f"Handler for '{cid}' returns simulated deterministic output instead of live integration transport",
                target_date="2026-12-14",
            ))

    reg_file = os.path.join(repo_root, "core", "automation_fabric", "connector_registry.py")
    if os.path.isfile(reg_file):
        with open(reg_file, "r", encoding="utf-8") as f:
            reg_src = f.read()
        std_section = reg_src.split("_init_enterprise_connectors", 1)[0]
        for cid in dict.fromkeys(re.findall(r'connector_id="([^"]+)"', std_section)):
            rows.append(GapRow(
                item=f"connector_standard:{cid}",
                category="connector",
                source="core/automation_fabric/connector_registry.py",
                status="NOT_CONFIGURED",
                clearing_action=f"Replace optimistic default HEALTHY state for '{cid}' with active endpoint health probe & OpenBao credential lease.",
                owner="builder",
                blocking=(cid == "conn_zonata_mcp_local"),
                blocking_reason="Default connector definition reports HEALTHY before real endpoint verification",
                target_date="2026-12-10",
            ))

    return rows


def _parse_jurisdictions(repo_root: str) -> List[GapRow]:
    rows: List[GapRow] = []
    for jp in sorted(glob.glob(os.path.join(repo_root, "packs", "jurisdictions", "*.json"))):
        with open(jp, "r", encoding="utf-8") as f:
            data = json.load(f)
        meta = data.get("metadata", {})
        code = meta.get("jurisdiction_code", os.path.basename(jp)[:-5].upper())
        name = meta.get("country_name", code)
        is_deep = bool(meta.get("is_deep_overlay"))
        unverified_sections = [
            sec for sec in ("tax_regime", "data_protection", "calendars", "payroll_regime")
            if isinstance(data.get(sec), dict) and str(data[sec].get("status", "")).upper() != "VERIFIED"
        ]
        if unverified_sections:
            rows.append(GapRow(
                item=f"jurisdiction:{code} ({name})",
                category="jurisdiction",
                source=os.path.relpath(jp, repo_root).replace("\\", "/"),
                status="UNVERIFIED",
                clearing_action=f"Commission qualified counsel & tax reviewer to replace template citations/holidays and verify {', '.join(unverified_sections)} for {code}.",
                owner="counsel",
                blocking=(code in ("US", "DE", "IN", "GB")),
                blocking_reason="Jurisdiction overlay sections remain UNVERIFIED and escalate determinations to human counsel (Rule 70)",
                target_date="2026-12-18" if is_deep else "2027-01-15",
            ))
    return rows


def _parse_security_posture_gaps(repo_root: str) -> List[GapRow]:
    rows: List[GapRow] = []
    exp_path = os.path.join(repo_root, "docs", "security", "PUBLIC_EXPOSURE_REPORT.md")
    if os.path.isfile(exp_path):
        with open(exp_path, "r", encoding="utf-8") as f:
            exp_txt = f.read()
        if "`PUBLIC`" in exp_txt:
            rows.append(GapRow(
                item="security_posture:github_visibility_public",
                category="security_exposure",
                source="docs/security/PUBLIC_EXPOSURE_REPORT.md",
                status="BLOCKED",
                clearing_action="Switch GitHub repository visibility back to PRIVATE and verify history/access controls, or explicitly sign off on public OSS distribution.",
                owner="owner",
                blocking=True,
                blocking_reason="Repository remains PUBLIC while pre-Step-1A historical commits remain in git history",
                target_date="2026-12-02",
            ))
        if "**SPDX License File** | `MISSING`" in exp_txt or not os.path.isfile(os.path.join(repo_root, "LICENSE")):
            rows.append(GapRow(
                item="security_posture:spdx_license_file",
                category="security_exposure",
                source="docs/security/PUBLIC_EXPOSURE_REPORT.md",
                status="NOT_CONFIGURED",
                clearing_action="Approve and commit authoritative SPDX LICENSE text matching intended commercial or open-source licensing.",
                owner="counsel",
                blocking=True,
                blocking_reason="Repository lacks an authoritative SPDX license designation",
                target_date="2026-12-06",
            ))

    sec_posture = os.path.join(repo_root, "docs", "security", "SECURITY_POSTURE.md")
    if os.path.isfile(sec_posture):
        with open(sec_posture, "r", encoding="utf-8") as f:
            sp_txt = f.read()
        unchecked = len(re.findall(r"^- \[ \]", sp_txt, re.MULTILINE))
        if unchecked > 0:
            rows.append(GapRow(
                item="security_posture:github_branch_protection_and_scanners",
                category="security_exposure",
                source="docs/security/SECURITY_POSTURE.md",
                status="NOT_CONFIGURED",
                clearing_action=f"Complete all {unchecked} unchecked owner settings in GitHub Repository Settings (branch protection, secret scanning, push protection, Dependabot updates).",
                owner="owner",
                blocking=True,
                blocking_reason="GitHub repository protection settings cannot be enforced by git files alone",
                target_date="2026-12-02",
            ))

    api_path = os.path.join(repo_root, "api_server.py")
    if os.path.isfile(api_path):
        with open(api_path, "r", encoding="utf-8", errors="ignore") as f:
            api_txt = f.read()
        if "_pad_registration_response" in api_txt:
            rows.append(GapRow(
                item="security_posture:registration_enumeration_requires_email_verified_signup",
                category="security_exposure",
                source="api_server.py",
                status="PARTIAL",
                clearing_action="Replace instant session token issuance on /api/auth/register with an email-verified signup flow returning a uniform response for both new and existing normalized emails.",
                owner="builder",
                blocking=True,
                blocking_reason="New registration returns a live session token while duplicate normalized emails return generic 409, leaving timing/outcome differentiation until email-verified signup is enforced",
                target_date="2026-12-12",
            ))

    storage_port_path = os.path.join(repo_root, "core", "ports", "storage.py")
    if os.path.isfile(storage_port_path):
        with open(storage_port_path, "r", encoding="utf-8", errors="ignore") as f:
            st_txt = f.read()
        if "class LocalStorageProvider" in st_txt and "target.write_bytes(data)" in st_txt:
            rows.append(GapRow(
                item="security_posture:local_storage_cleartext_raw_record_uploads",
                category="security_exposure",
                source="core/ports/storage.py",
                status="PARTIAL",
                clearing_action="Add at-rest envelope encryption for LocalStorageProvider or keep local storage disabled outside dev/test in favor of SSE-KMS S3/R2 storage.",
                owner="builder",
                blocking=True,
                blocking_reason="LocalStorageProvider writes raw unencrypted record upload bytes directly to local disk (target.write_bytes(data))",
                target_date="2026-12-12",
            ))

    portfolio_path = os.path.join(repo_root, "core", "portfolio.py")
    if os.path.isfile(api_path) and os.path.isfile(portfolio_path):
        with open(portfolio_path, "r", encoding="utf-8", errors="ignore") as f:
            pf_txt = f.read()
        if "def register_company" in pf_txt and "acquire_company_lock" not in pf_txt:
            rows.append(GapRow(
                item="security_posture:register_company_route_scope_and_one_company_lock",
                category="security_exposure",
                source="core/portfolio.py",
                status="PARTIAL",
                clearing_action="Enforce db_tenant_scope and acquire_company_lock inside CompanyPortfolioManager.register_company (and internal bootstrappers or migration RLS) so direct Python callers cannot bypass caller-enforced HTTP route locks.",
                owner="builder",
                blocking=False,
                blocking_reason="HTTP /api/onboard (fix-066) enforces db_tenant_scope + acquire_company_lock and /api/employees returns 409 COMPANY_REQUIRED, but CompanyPortfolioManager.register_company itself still lacks internal lock/scope enforcement for direct Python callers and companies is not RLS-forced in migration 0045.",
                target_date="2026-12-12",
            ))
    return rows


def _parse_step_report_and_preflight_gaps(repo_root: str) -> List[GapRow]:
    rows: List[GapRow] = []

    step_expectations = {
        "STEP1_REPORT.md": ("builder", True, "UNVERIFIED_ON_REAL_HOST", "Run Step 1-9 qualification scenarios inside Linux multi-service integration stack rather than only Termux SQLite mocks.", "Termux/aarch64 phone workspace lacks live PG16/Temporal/OpenBao containers outside GitHub CI", "2026-12-06"),
        "STEP2_REPORT.md": ("owner", True, "NOT_CONFIGURED", "Configure real LLM provider API keys, spend caps, and production PG16 tenant budget ceilings.", "Step 2 executes on sandbox models without real API keys or spend caps", "2026-12-06"),
        "STEP3_REPORT.md": ("builder", False, "UNVERIFIED_ON_REAL_DEVICE", "Qualify HostAgent pairing, desktop accessibility providers, and browser hand-off on real desktop/browser hosts.", "Native desktop UI backends report NATIVE_ACCESSIBILITY_BACKEND_NOT_IMPLEMENTED / NO_DISPLAY", "2026-12-20"),
        "STEP4_REPORT.md": ("builder", True, "NOT_CONFIGURED", "Provision Temporal cluster and wire live LangGraph/ADK endpoints behind runtime ports.", "Temporal/LangGraph/ADK external runtime adapters fail-closed as NOT_CONFIGURED without server endpoints", "2026-12-08"),
        "STEP5_REPORT.md": ("owner", True, "SANDBOX", "Deploy live OpenBao and Keycloak instances with Shamir key custody and OIDC JWKS validation.", "Step 5 uses SandboxSecretsProvider/SandboxIdentityProvider without live Vault/OIDC URLs", "2026-12-08"),
        "STEP6_REPORT.md": ("builder", False, "PARTIAL", "Bind external intake sandbox runner to isolated container and live GitHub App transport; keep evolution OFF for launch.", "Evolution stays OFF by default (Rule 50/84); live intake container needed only prior to enabling evolution", "2026-12-28"),
        "STEP7_REPORT.md": ("builder", True, "PARTIAL", "Wire Step 7 departmental adapters/benchmarks into integration environment & main CI.", "STEP7_REPORT.md shows Sub-Step 7M CI Run ID Pending and in-memory adapter fallbacks", "2026-12-08"),
        "STEP8_REPORT.md": ("owner", True, "DRAFT", "Replace hardcoded pilot checks with Step 10G evidence gate and complete human review on selected launch sectors/jurisdictions.", "STEP8_REPORT.md summary shows Pending/IN PROGRESS IDs and zero expert sign-offs", "2026-12-10"),
        "STEP9_REPORT.md": ("owner", True, "DRAFT", "Configure live billing adapter (Paddle/Stripe/Lago) and execute live Playwright E2E/PWA verification.", "Step 9 uses SandboxBillingAdapter and draft snippet accessibility checks", "2026-12-15"),
    }

    marker_re = re.compile(r"(NOT_CONFIGURED|NOT_IMPLEMENTED|NO_DISPLAY|Pending|Sandbox|Residual Risks|IN PROGRESS)", re.IGNORECASE)
    for fname, (owner, blocking, status, action, reason, target_date) in step_expectations.items():
        fpath = os.path.join(repo_root, "docs", "reports", fname)
        if not os.path.isfile(fpath):
            continue
        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if marker_re.search(txt):
            slug = fname.replace("_REPORT.md", "").lower()
            rows.append(GapRow(
                item=f"{slug}_report:open_runtime_and_verification_items",
                category="step_report",
                source=f"docs/reports/{fname}",
                status=status,
                clearing_action=action,
                owner=owner,
                blocking=blocking,
                blocking_reason=reason,
                target_date=target_date,
            ))

    # Inspect DRAFT_ACR_VPAT.md directly
    vpat_path = os.path.join(repo_root, "docs", "accessibility", "DRAFT_ACR_VPAT.md")
    if os.path.isfile(vpat_path):
        with open(vpat_path, "r", encoding="utf-8") as f:
            vpat_txt = f.read()
        criteria_count = len(re.findall(r"\*\*\d+\.\d+\.\d+\s+", vpat_txt))
        rows.append(GapRow(
            item=f"accessibility:draft_acr_vpat_{criteria_count}_criteria",
            category="external_audit",
            source="docs/accessibility/DRAFT_ACR_VPAT.md",
            status="DRAFT",
            clearing_action=f"Commission external WCAG 2.2 AA auditor to replace DRAFT_ACR_VPAT.md ({criteria_count} criteria audited via regex) with full conformance report.",
            owner="expert",
            blocking=True,
            blocking_reason="Internal script cannot self-certify WCAG 2.2 AA compliance (Rule 87)",
            target_date="2026-12-16",
        ))

    # Inspect PILOT_READINESS_REPORT.md & pilot_readiness.py
    pilot_rep = os.path.join(repo_root, "docs", "reports", "PILOT_READINESS_REPORT.md")
    pilot_script = os.path.join(repo_root, "scripts", "pilot_readiness.py")
    if os.path.isfile(pilot_rep) or os.path.isfile(pilot_script):
        unsigned = os.path.isfile(pilot_rep) and "_____" in open(pilot_rep, "r", encoding="utf-8").read()
        hardcoded = os.path.isfile(pilot_script) and "= True" in open(pilot_script, "r", encoding="utf-8").read()
        if unsigned or hardcoded:
            rows.append(GapRow(
                item="pilot_gate:unsigned_charter_and_hardcoded_pilot_script",
                category="step_report",
                source="docs/reports/PILOT_READINESS_REPORT.md",
                status="DRAFT",
                clearing_action="Supersede hardcoded checks in scripts/pilot_readiness.py with Step 10G launch_readiness.py and collect signed partner agreements.",
                owner="owner",
                blocking=True,
                blocking_reason="PILOT_READINESS_REPORT.md lacks executive/DPO signatures and pilot_readiness.py hardcodes boolean pass flags",
                target_date="2026-12-10",
            ))

    # Inspect PUBLIC_GA_FINAL_AUTHORITATIVE_RELEASE_REPORT.md & RELEASE_BLOCKER_LEDGER.md
    ga_rep = os.path.join(repo_root, "docs", "reports", "PUBLIC_GA_FINAL_AUTHORITATIVE_RELEASE_REPORT.md")
    if os.path.isfile(ga_rep) and "BLOCKED" in open(ga_rep, "r", encoding="utf-8").read():
        rows.append(GapRow(
            item="public_ga:gate_g10_real_playwright_e2e_unrun",
            category="step_report",
            source="docs/reports/PUBLIC_GA_FINAL_AUTHORITATIVE_RELEASE_REPORT.md",
            status="BLOCKED",
            clearing_action="Execute real Chromium Playwright E2E suite (.github/workflows/e2e-browser.yml) against deployed integration gateway.",
            owner="builder",
            blocking=True,
            blocking_reason="Real browser E2E journeys remain unexecuted on Chromium runner",
            target_date="2026-12-09",
        ))

    ledger_rep = os.path.join(repo_root, "docs", "reports", "RELEASE_BLOCKER_LEDGER.md")
    if os.path.isfile(ledger_rep) and "BLK-01" in open(ledger_rep, "r", encoding="utf-8").read():
        rows.append(GapRow(
            item="public_ga:blk01_05_paid_hosting_pitr_worm_webhooks",
            category="step_report",
            source="docs/reports/RELEASE_BLOCKER_LEDGER.md",
            status="NOT_CONFIGURED",
            clearing_action="Owner provisions persistent compute, HA PG16 PITR, off-host WORM Object Lock backups, and live payment webhooks.",
            owner="owner",
            blocking=True,
            blocking_reason="Release Blocker Ledger Category A items (BLK-01..BLK-05) require funded production infrastructure",
            target_date="2026-12-12",
        ))

    # Inspect core/action_gateway.py vs step2-intelligence-execution fix-lane queue
    ag_path = os.path.join(repo_root, "core", "action_gateway.py")
    if os.path.isfile(ag_path):
        with open(ag_path, "r", encoding="utf-8") as f:
            ag_src = f.read()
        if "with tenant_scope(envelope.tenant_id, envelope.company_id):" not in ag_src:
            rows.append(GapRow(
                item="fix_lane:step2_step3_unmerged_remediations",
                category="step_report",
                source="core/action_gateway.py",
                status="PARTIAL",
                clearing_action="Port missing tenant_scope, Decimal(amount_usd), budget guard, and verification layer remediations from step2-intelligence-execution via signed Rule 85 fix-<id> requests in 10B.",
                owner="builder",
                blocking=True,
                blocking_reason="Step 2 ActionGateway/BudgetGuard tenant-scope & precision remediations are not yet present in main/action_gateway.py",
                target_date="2026-12-03",
            ))

    # Inspect Rule 85 fix-<id> requests on disk: any unsigned request stays visibly blocking (Rule 85/88)
    fix_dir = os.path.join(repo_root, "security", "fix_requests")
    if os.path.isdir(fix_dir):
        try:
            import pathlib
            from core.readiness.fix_lane import build_fix_tracker

            tracker = build_fix_tracker(pathlib.Path(repo_root))
            for row in tracker.get("fixes", []):
                needs_oc = row.get("opencode_review") != "APPROVED"
                needs_owner = not bool(row.get("owner_signed"))
                if needs_oc or needs_owner:
                    missing_parts = []
                    if needs_oc:
                        missing_parts.append("external OpenCode Appendix A review digest")
                    if needs_owner:
                        missing_parts.append("Owner signature")
                    fix_id = row["fix_id"]
                    rows.append(GapRow(
                        item=f"fix_lane:{fix_id}_pending_signatures",
                        category="fix_lane",
                        source=f"security/fix_requests/{fix_id}.md",
                        status="UNVERIFIED",
                        clearing_action=f"Obtain {' and '.join(missing_parts)} for {fix_id} ({row['title'][:80]}).",
                        owner="owner",
                        blocking=True,
                        blocking_reason="Rule 85 requires independent OpenCode review and Owner signature for every protected-file fix-<id>",
                        target_date="2026-12-05",
                    ))
        except Exception:
            pass

    # Mandatory Step 10C/10D/10E owner-gated external & soak requirements cited strictly against existing STEP10_REPORT.md & runbooks/docs
    rows.extend([
        GapRow(
            item="step10c:live_multiday_soak_minimum_7_days",
            category="operations_soak",
            source="docs/reports/STEP10_REPORT.md",
            status="NOT_READY",
            clearing_action="Provision staging cluster and run continuous >=7 day soak with scheduled chaos drills and zero duplicate/leak/approval regressions.",
            owner="owner",
            blocking=True,
            blocking_reason="Rule 90 forbids launch claims without continuous multi-day soak evidence on production-like infrastructure",
            target_date="2026-12-20",
        ),
        GapRow(
            item="step10d:external_pentest_and_ai_red_team",
            category="external_audit",
            source="docs/reports/STEP10_REPORT.md",
            status="UNVERIFIED",
            clearing_action="Owner commissions independent penetration test & AI red team; track findings to external verifier retest sign-off.",
            owner="owner",
            blocking=True,
            blocking_reason="Rule 87 requires external security verification before owner go decision",
            target_date="2026-12-18",
        ),
        GapRow(
            item="step10d:legal_oss_agpl_data_act_cra_audit",
            category="external_audit",
            source="docs/reports/STEP10_REPORT.md",
            status="UNVERIFIED",
            clearing_action="Qualified legal counsel audits OSS register (AGPL/GPL boundaries), Terms/DPA, EU Data Act, and CRA procedures.",
            owner="counsel",
            blocking=True,
            blocking_reason="External legal sign-off is required before commercial customer onboarding",
            target_date="2026-12-16",
        ),
        GapRow(
            item="step10d:regional_privacy_impact_assessments",
            category="external_audit",
            source="docs/reports/STEP10_REPORT.md",
            status="UNVERIFIED",
            clearing_action="Complete and sign regional DPIA / transfer assessments for each active deployment cell.",
            owner="counsel",
            blocking=True,
            blocking_reason="GDPR/regional compliance requires reviewed PIA per region cell prior to live customer PII",
            target_date="2026-12-16",
        ),
        GapRow(
            item="step10e:live_oncall_paging_and_openbao_share_ceremony",
            category="operations_soak",
            source="docs/reports/STEP10_REPORT.md",
            status="NOT_READY",
            clearing_action="Select paging provider, staff rotation, hold live OpenBao Shamir share-recovery ceremony, and archive drill receipts.",
            owner="owner",
            blocking=True,
            blocking_reason="Human on-call paging and offline share custody cannot be self-certified solely by automated drills",
            target_date="2026-12-15",
        ),
    ])

    return rows


def _parse_prompt03_truth_gaps(root: str) -> List[GapRow]:
    rows: List[GapRow] = []
    untested = (
        (
            "settings:files_antivirus_enabled_behaviour_test",
            "files_antivirus_enabled",
            "Prompt 06",
            "storage-backed upload quarantine",
        ),
        (
            "settings:coworker_working_hours_behaviour_test",
            "coworker_working_hours",
            "Prompt 04",
            "scheduled background missions",
        ),
        (
            "settings:term_allowed_command_prefixes_behaviour_test",
            "term_allowed_command_prefixes",
            "Prompt 05",
            "allowed-terminal command execution",
        ),
        (
            "settings:records_retention_years_general_behaviour_test",
            "records_retention_years_general",
            "Prompt 06",
            "general record retention expiry",
        ),
        (
            "settings:user_scope_override_behaviour_test",
            "user-scope override",
            "Prompt 06",
            "user override precedence without bypassing company hard limits",
        ),
    )
    for item, key, prompt, detail in untested:
        rows.append(GapRow(
            item=item,
            category="settings_truth",
            source="docs/reviews/03-settings-control-centre-review.md",
            status="IMPLEMENTED_UNVERIFIED",
            clearing_action=(
                f"Add an automated behaviour test for {key} proving {detail}; "
                f"scheduled with {prompt} before labelling the setting Enforced (tested)."
            ),
            owner="builder",
            blocking=False,
            blocking_reason=(
                "Enforcement wiring exists but no registered behaviour test proves the setting changes runtime behaviour."
            ),
            target_date="2026-12-31",
        ))
    rows.extend([
        GapRow(
            item="ci:hardcoded_prompt03_test_postgres_credentials",
            category="ci_hygiene",
            source=".github/workflows/ci.yml",
            status="PARTIAL",
            clearing_action=(
                "Owner moves the CI-only PostgreSQL test credentials at lines 360, 361 and 370 "
                "to repository secrets or job-generated ephemeral values; schedule with Prompt 06."
            ),
            owner="owner",
            blocking=False,
            blocking_reason="Workflow contains hardcoded CI-only test database credentials for the ephemeral service container.",
            target_date="2026-12-31",
        ),
        GapRow(
            item="fix_lane:fix-073_same_tool_review",
            category="fix_lane",
            source="security/fix_requests/fix-073.md",
            status="UNVERIFIED",
            clearing_action=(
                "Owner obtains an independent external OpenCode Appendix A review for fix-073; "
                "the recorded review was written by the same tool that authored the fix; track with Prompt 06 sign-off."
            ),
            owner="owner",
            blocking=True,
            blocking_reason="Rule 85 independent-review intent is not met when author and reviewer are the same tool.",
            target_date="2026-12-31",
        ),
        GapRow(
            item="auth:register_ignores_company_name",
            category="onboarding_defect",
            source="evidence/prove-it/local-dry-run/LOCAL_DRY_RUN_PROVE_IT.md",
            status="PARTIAL",
            clearing_action=(
                "Medium severity: fix POST /api/auth/register so supplied company_name is preserved "
                "instead of creating '<user_name> Enterprise', with a failing-first HTTP test."
            ),
            owner="builder",
            blocking=False,
            blocking_reason=(
                "Registration succeeded but ignored supplied company_name during the Prompt 07 local dry-run "
                "(created 's1hotel Owner Enterprise' instead of 'Emerald Bay Hotel')."
            ),
            target_date="2026-12-31",
        ),
        GapRow(
            item="docker_staging:test_11_production_refuses_unintended_sqlite_fallback",
            category="ci_hygiene",
            source=".github/workflows/docker_staging_qualification.yml",
            status="PARTIAL",
            clearing_action=(
                "Clear ZONATA_DB_DIALECT alongside DATABASE_URL in "
                "tests/test_clean_production_mode.py step 5 so staging fallback verification matches "
                "isolated local execution (1 passed). Pre-existing before PR #59 (run 49759721426 on 1a09b9b)."
            ),
            owner="owner",
            blocking=False,
            blocking_reason=(
                "Docker Staging workflow exports ZONATA_DB_DIALECT=postgresql while test step 5 only pops "
                "DATABASE_URL; production fail-closed guard passes in isolation (1 passed)."
            ),
            target_date="2026-12-31",
        ),
    ])
    return rows


def collect_gap_rows(
    repo_root: Optional[str] = None,
    capability_status_path: Optional[str] = None,
    department_status_path: Optional[str] = None,
) -> List[GapRow]:
    """Collects and validates all non-live/open GapRow entries across all required sources."""
    root = os.path.abspath(repo_root or os.getcwd())
    cap_path = capability_status_path or os.path.join(root, "docs", "reports", "CAPABILITY_STATUS.md")
    dept_path = department_status_path or os.path.join(root, "docs", "reports", "DEPARTMENT_CAPABILITY_STATUS.md")

    rows: List[GapRow] = []
    rows.extend(_parse_capability_status(cap_path))
    rows.extend(_parse_department_status(dept_path))
    rows.extend(_parse_industry_overlays(root))
    rows.extend(_parse_connector_catalog(root))
    rows.extend(_parse_jurisdictions(root))
    rows.extend(_parse_security_posture_gaps(root))
    rows.extend(_parse_step_report_and_preflight_gaps(root))
    rows.extend(_parse_prompt03_truth_gaps(root))

    rows.sort(key=lambda r: (0 if r.blocking else 1, r.category, r.item))
    validate_gap_rows(rows)
    return rows


def generate_gap_register_markdown(
    repo_root: Optional[str] = None,
    capability_status_path: Optional[str] = None,
    department_status_path: Optional[str] = None,
    extra_rows: Optional[Sequence[GapRow]] = None,
) -> str:
    """Renders docs/reports/GAP_REGISTER.md deterministically from collected data sources."""
    rows = collect_gap_rows(
        repo_root=repo_root,
        capability_status_path=capability_status_path,
        department_status_path=department_status_path,
    )
    if extra_rows:
        validate_gap_rows(extra_rows)
        rows = sorted(list(rows) + list(extra_rows), key=lambda r: (0 if r.blocking else 1, r.category, r.item))
        validate_gap_rows(rows)

    blocking_count = sum(1 for r in rows if r.blocking)
    non_blocking_count = len(rows) - blocking_count

    by_category: Dict[str, int] = {}
    for r in rows:
        by_category[r.category] = by_category.get(r.category, 0) + 1

    lines = [
        "# ZONATA Authoritative Launch Gap Register (Rule 88)",
        "",
        "**Generated From Repository Data Sources Only (Deterministic Build — Never Hand-Edited)**",
        f"**Total Open / Non-Live Items:** `{len(rows)}` (`{blocking_count}` launch-blocking, `{non_blocking_count}` non-blocking)",
        "**Summary by Domain:** " + ", ".join(f"`{k}`: {by_category[k]}" for k in sorted(by_category)),
        "",
        "## Open & Non-Live Register",
        "",
        "| Item | Category | Status | What Clears It | Who Clears It | Blocking for Launch | Target Date | Source |",
        "|:---|:---|:---|:---|:---|:---|:---|:---|",
    ]

    for r in rows:
        block_cell = f"{'Yes' if r.blocking else 'No'} — {_escape_md_cell(r.blocking_reason)}"
        lines.append(
            f"| `{_escape_md_cell(r.item)}` | `{_escape_md_cell(r.category)}` | **{_escape_md_cell(r.status)}** | {_escape_md_cell(r.clearing_action)} | `{_escape_md_cell(r.owner)}` | {block_cell} | `{_escape_md_cell(r.target_date)}` | `{_escape_md_cell(r.source)}` |"
        )

    lines.append("")
    return "\n".join(lines)
