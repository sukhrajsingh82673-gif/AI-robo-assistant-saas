"""Tests for Step 1 PR 2: extended core/ports contracts and import-boundary CI gate."""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def test_core_ports_exposes_all_step1_contracts() -> None:
    import core.ports as ports

    for sym in (
        "LLMGatewayPort",
        "AgentRuntimePort",
        "ToolExecutionPort",
        "AuthorizationPort",
        "MemoryPort",
        "WorkflowEnginePort",
        "StoragePort",
        "ObservabilityPort",
        "IntegrationPort",
        "EvidencePort",
    ):
        assert hasattr(ports, sym), f"Missing contract {sym} in core.ports"

    assert ports.FailClosedAuthorizationProvider().evaluate(
        ports.AuthorizationRequest(
            tenant_id="t1",
            identity_id="u1",
            role="agent",
            capability="pay",
            target="inv_1",
        )
    ).decision == ports.AuthDecision.DENY
    assert ports.NotImplementedIntegrationProvider("slack").probe().status == ports.PortStatus.NOT_IMPLEMENTED


def test_repo_passes_import_boundary_check() -> None:
    from check_import_boundaries import check_boundaries

    violations = check_boundaries(REPO_ROOT)
    assert violations == [], f"Import boundary violations found: {violations}"


def test_import_boundary_checker_catches_synthetic_violations(tmp_path: pathlib.Path) -> None:
    from check_import_boundaries import check_boundaries

    (tmp_path / "core" / "ports").mkdir(parents=True)
    (tmp_path / "core" / "api" / "routes").mkdir(parents=True)
    (tmp_path / "core" / "industry_packs").mkdir(parents=True)
    (tmp_path / "core" / "ports" / "bad.py").write_text("import api_server\n", encoding="utf-8")
    (tmp_path / "core" / "bad_gw.py").write_text("from core.model_gateway_v4 import model_gateway_v4\n", encoding="utf-8")
    (tmp_path / "core" / "api" / "routes" / "r.py").write_text("import api_server\n", encoding="utf-8")
    (tmp_path / "core" / "industry_packs" / "p.py").write_text("from core.authority import types\n", encoding="utf-8")

    violations = check_boundaries(tmp_path)
    joined = "\n".join(violations)
    assert "PORTS_PURITY" in joined
    assert "DEPRECATED_GATEWAY" in joined
    assert "ROUTE_BACK_IMPORT" in joined
    assert "INDUSTRY_KERNEL_BOUNDARY" in joined
