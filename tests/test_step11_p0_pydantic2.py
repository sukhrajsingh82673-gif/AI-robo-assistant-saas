#!/usr/bin/env python3
"""
Step 11 Phase 0 Acceptance Tests — Pydantic 2 Dual-Compatibility Migration (fix-008)
====================================================================================
Reproduces Pydantic v1-only constructs in protected files (failing first) and
verifies clean dual-compatibility across Pydantic 1.10.27 and Pydantic 2.x semantics
plus Rule 85 fix-008 registration.
"""

from __future__ import annotations

import pathlib
import re
import yaml
import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

PYDANTIC_MIGRATION_FILES = [
    "core/departments/schema.py",
    "core/llm/typed_output.py",
    "core/ports/llm.py",
    "core/tools/contract.py",
    "core/tools/registry.py",
    "core/agents/runtime.py",
]


class TestStep11Pydantic2Compat:
    def test_01_departments_schema_removes_v1_only_regex_kwarg(self):
        src = (REPO_ROOT / "core" / "departments" / "schema.py").read_text(encoding="utf-8")
        # Raw `regex=` in Field(...) raises PydanticUserError on Pydantic 2.x
        assert "regex=" not in src, "core/departments/schema.py still contains Pydantic v1-only regex= kwarg"

        from core.departments.schema import DepartmentPackManifest, DepartmentPackMetadata

        meta = DepartmentPackMetadata(
            name="finance",
            display_name="Finance",
            version="1.2.3",
            description="Finance pack",
            owner_team="cfo",
        )
        manifest = DepartmentPackManifest(metadata=meta)
        assert manifest.manifest_version == "zonata.department-pack/v1"

    def test_02_llm_typed_output_and_tools_use_v2_compatible_serialization(self):
        typed_src = (REPO_ROOT / "core" / "llm" / "typed_output.py").read_text(encoding="utf-8")
        llm_src = (REPO_ROOT / "core" / "ports" / "llm.py").read_text(encoding="utf-8")
        contract_src = (REPO_ROOT / "core" / "tools" / "contract.py").read_text(encoding="utf-8")
        registry_src = (REPO_ROOT / "core" / "tools" / "registry.py").read_text(encoding="utf-8")
        runtime_src = (REPO_ROOT / "core" / "agents" / "runtime.py").read_text(encoding="utf-8")

        assert "model_validate" in typed_src
        assert "model_json_schema" in llm_src
        assert "model_json_schema" in contract_src
        assert "model_dump" in registry_src
        assert "model_dump" in runtime_src

    def test_03_simulated_pydantic_v2_model_contract_works_across_helpers(self):
        from core.llm.typed_output import parse_and_validate
        from core.tools.contract import ToolContract, SideEffectClass
        from core.authority.types import ActionClass

        class V2StyleModel:
            def __init__(self, value: str):
                self.value = value

            @classmethod
            def model_validate(cls, data):
                if "value" not in data:
                    raise ValueError("missing value")
                return cls(value=str(data["value"]))

            @classmethod
            def model_json_schema(cls):
                return {"type": "object", "properties": {"value": {"type": "string"}}}

            def model_dump(self):
                return {"value": self.value}

        res, err = parse_and_validate('{"value": "ok"}', V2StyleModel)
        assert err is None
        assert isinstance(res, V2StyleModel) and res.value == "ok"

        class DummyTool(ToolContract):
            name = "v2_compat_dummy"
            description = "Dummy"
            version = "1.0.0"
            side_effect_class = SideEffectClass.READ
            required_capability = "database"
            required_action_class = ActionClass.READ_INTERNAL
            input_schema = V2StyleModel
            output_schema = V2StyleModel

            def execute(self, tenant_id, company_id, principal_id, args, idempotency_key=None):
                return V2StyleModel("ok")

        desc = DummyTool().to_dict()
        assert desc["input_schema"]["type"] == "object"
        assert desc["output_schema"]["type"] == "object"

    def test_04_fix_008_documented_structural_and_awaits_owner_signature(self):
        from core.readiness.fix_lane import load_fix_request, validate_protected_changes, _git_changed_since_baseline

        f8 = REPO_ROOT / "security" / "fix_requests" / "fix-008.md"
        assert f8.exists(), "fix-008.md missing for Pydantic 2 migration"
        rec = load_fix_request(f8)
        recorded_paths = {e["path"] for e in rec.protected_files}
        assert set(PYDANTIC_MIGRATION_FILES).issubset(recorded_paths)
        # Rule 2 & 85: awaits owner signature unless signed
        assert rec.opencode_review.get("status") == "PENDING_EXTERNAL_OPENCODE_REVIEW"
        assert rec.owner_signature.get("signed") is False

        changed = _git_changed_since_baseline(REPO_ROOT, "step10-baseline")
        struct_res = validate_protected_changes(REPO_ROOT, changed, strict_signatures=False)
        assert struct_res["status"] == "PASS", struct_res
        strict_res = validate_protected_changes(REPO_ROOT, changed, strict_signatures=True)
        assert strict_res["status"] == "FAIL"
