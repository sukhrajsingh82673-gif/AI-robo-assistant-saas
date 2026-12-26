"""Tests for Step 1 PR 3: compatibility shim markers point to canonical engines."""

from __future__ import annotations

import ast
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

EXPECTED_SHIMS = {
    "core/agent_factory_runtime.py": "agent_factory",
    "core/coworker/agent_factory_v2.py": "agent_factory",
    "core/coworker/template_factory.py": "agent_factory",
    "core/factory_integration.py": "agent_factory",
    "core/secret_vault.py": "core.vault.vault",
    "core/approval_binder.py": "core.authority.approvals",
    "core/approval_revocation.py": "core.authority.approvals",
    "core/browser_robot.py": "core.ports.browser",
    "core/model_gateway.py": "core.ports.llm",
    "core/model_gateway_v4.py": "core.ports.llm",
    "core/model_router_v6.py": "core.ports.llm",
    "core/cognitive_model_router.py": "core.ports.llm",
}


def test_all_retired_modules_declare_deprecation_and_canonical_replacement() -> None:
    for rel, expected_canon in EXPECTED_SHIMS.items():
        path = REPO_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        assigns = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                try:
                    assigns[node.targets[0].id] = ast.literal_eval(node.value)
                except Exception:
                    pass
        assert assigns.get("__deprecated__") is True, f"{rel} missing __deprecated__ = True"
        assert assigns.get("__canonical_replacement__") == expected_canon, (
            f"{rel} expected __canonical_replacement__={expected_canon!r}, got {assigns.get('__canonical_replacement__')!r}"
        )
