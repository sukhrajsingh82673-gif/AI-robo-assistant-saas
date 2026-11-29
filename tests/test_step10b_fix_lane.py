#!/usr/bin/env python3
"""
Step 10B Acceptance Tests — Rule 85 Fix Lane & Integration Environment Topology
==============================================================================
Verifies:
1. Rule 85 fix-request schema, CI gate rejection of unsigned/missing fix requests,
   drive-by change detection, and tracker generation.
2. Integration compose stacks (all services + separate status cell, zero `:latest`
   tags, zero plaintext secrets) and multi-tenant all-feature-flags-on bootstrap.
"""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys
import tempfile

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestStep10bFixLane:
    def test_01_fix_request_template_and_existing_fixes_parse_structurally(self):
        from core.readiness.fix_lane import (
            load_all_fix_requests,
            validate_fix_lane,
            build_fix_tracker,
        )

        template_path = REPO_ROOT / "security" / "fix_requests" / "FIX_REQUEST_TEMPLATE.md"
        assert template_path.exists()
        reqs = load_all_fix_requests(REPO_ROOT)
        assert len(reqs) >= 5
        ids = [r.fix_id for r in reqs]
        assert ids == sorted(ids)
        # Structural check passes for builder-prepared fix requests
        struct_res = validate_fix_lane(REPO_ROOT, strict_signatures=False)
        assert struct_res["status"] == "PASS", f"Unexpected structural failures: {struct_res}"
        # Strict check must refuse until external OpenCode + Owner sign off (Rule 85/87)
        strict_res = validate_fix_lane(REPO_ROOT, strict_signatures=True)
        assert strict_res["status"] == "FAIL"
        assert any("opencode_review" in e or "owner_signature" in e for e in strict_res["errors"])

        tracker = build_fix_tracker(REPO_ROOT)
        assert tracker["total_fixes"] == len(reqs)

    def test_02_protected_change_without_signed_fix_fails_ci(self):
        from core.readiness.fix_lane import FixLaneViolationError, validate_protected_changes

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "security" / "fix_requests").mkdir(parents=True)
            (root / "core").mkdir()
            (root / "core" / "sample.py").write_text("x = 1\n", encoding="utf-8")
            (root / "security" / "protected_paths_step10.yaml").write_text(
                yaml.safe_dump(
                    {
                        "protected_directories": ["core/"],
                        "protected_files": [],
                        "allowed_step10_paths": ["core/readiness/", "security/fix_requests/"],
                        "pre_step10_working_tree_hardening": [],
                    }
                ),
                encoding="utf-8",
            )

            # Case 1: Protected change with NO fix request at all -> FAIL
            res_missing = validate_protected_changes(
                repo_root=root,
                changed_files=["core/sample.py"],
                strict_signatures=True,
            )
            assert res_missing["status"] == "FAIL"
            assert "MISSING_FIX_REQUEST" in " ".join(res_missing["errors"])

            # Case 2: Protected change with UNSIGNED fix request -> strict FAIL
            post_sha = _sha256_text("x = 1\n")
            unsigned_doc = (
                "---\n"
                + yaml.safe_dump(
                    {
                        "fix_id": "fix-901",
                        "title": "Sample fix",
                        "status": "IMPLEMENTED",
                        "protected_files": [
                            {
                                "path": "core/sample.py",
                                "pre_fix_sha256": "0" * 64,
                                "post_fix_sha256": post_sha,
                            }
                        ],
                        "failing_first_test": {
                            "test_file": "tests/test_sample.py",
                            "command": "pytest tests/test_sample.py",
                            "exit_code_before": 1,
                            "observed_failure": "AssertionError",
                        },
                        "minimal_diff": {
                            "summary": "Changed x from 0 to 1",
                            "lines_changed": 1,
                        },
                        "regression_before": {
                            "command": "pytest tests/",
                            "passed": 100,
                            "failed": 1,
                            "exit_code": 1,
                        },
                        "regression_after": {
                            "command": "pytest tests/",
                            "passed": 101,
                            "failed": 0,
                            "exit_code": 0,
                        },
                        "opencode_review": {
                            "status": "PENDING_EXTERNAL_OPENCODE_REVIEW",
                            "reviewer": None,
                            "review_digest": None,
                        },
                        "owner_signature": {
                            "signed": False,
                            "signer": None,
                            "signature_digest": None,
                        },
                    },
                    sort_keys=False,
                )
                + "---\n\nBody\n"
            )
            (root / "security" / "fix_requests" / "fix-901.md").write_text(
                unsigned_doc, encoding="utf-8"
            )
            res_unsigned = validate_protected_changes(
                repo_root=root,
                changed_files=["core/sample.py"],
                strict_signatures=True,
            )
            assert res_unsigned["status"] == "FAIL"

            # Case 3: Drive-by undocumented extra file -> FAIL even structurally
            res_driveby = validate_protected_changes(
                repo_root=root,
                changed_files=["core/sample.py", "core/other.py"],
                strict_signatures=False,
            )
            assert res_driveby["status"] == "FAIL"

            # Case 4: Signed OpenCode + Owner fix request -> STRICT PASS
            signed_doc = unsigned_doc.replace(
                "PENDING_EXTERNAL_OPENCODE_REVIEW", "APPROVED"
            ).replace("reviewer: null", 'reviewer: "opencode-ci"').replace(
                "review_digest: null", f'review_digest: "{_sha256_text("rev")}"'
            ).replace("signed: false", "signed: true").replace(
                "signer: null", 'signer: "sukhraj"'
            ).replace(
                "signature_digest: null", f'signature_digest: "{_sha256_text("sig")}"'
            )
            (root / "security" / "fix_requests" / "fix-901.md").write_text(
                signed_doc, encoding="utf-8"
            )
            res_signed = validate_protected_changes(
                repo_root=root,
                changed_files=["core/sample.py"],
                strict_signatures=True,
            )
            assert res_signed["status"] == "PASS", res_signed

    def test_03_integration_environment_compose_and_feature_flags_bootstrap(self):
        from core.readiness.integration_env import (
            validate_integration_compose,
            bootstrap_integration_tenants,
        )

        comp_res = validate_integration_compose(REPO_ROOT)
        assert comp_res["status"] == "PASS", comp_res
        required_services = {
            "postgres",
            "temporal",
            "openbao",
            "keycloak",
            "nginx-ingress",
            "seaweedfs",
            "zonata-api",
            "zonata-worker",
            "host-agent-harness",
            "browser-worker",
            "otel-collector",
            "prometheus",
            "alertmanager",
            "grafana",
        }
        assert required_services.issubset(set(comp_res["services"]))
        assert "status-page-web" in comp_res["status_cell_services"]
        assert "status-page-probe" in comp_res["status_cell_services"]
        assert comp_res["unpinned_images"] == []

        boot = bootstrap_integration_tenants()
        assert len(boot["tenants"]) >= 3
        for tenant_id, flags in boot["feature_flags_by_tenant"].items():
            assert all(flags.values()), f"Not all flags ON for {tenant_id}: {flags}"
        assert boot["spend_cap_cents"] > 0
        assert boot["region_cell"] == "eu-central-1"

    def test_04_ci_script_rejects_unsigned_fix_requests_with_nonzero_exit(self):
        proc = subprocess.run(
            [sys.executable, "scripts/check_fix_lane.py"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 1
        assert "fix-001" in proc.stdout or "fix-001" in proc.stderr

    def test_05_pre_fix_sha_forgery_status_guard_traversal_and_no_blanket_exemption(self):
        from core.readiness.fix_lane import (
            is_protected_step1_to_9_path,
            validate_protected_changes,
            _load_step10_policy,
        )
        from core.readiness.integration_env import _check_compose_images_and_secrets
        from core.readiness.gap_register import collect_gap_rows

        policy = _load_step10_policy(REPO_ROOT)
        assert is_protected_step1_to_9_path(".github/workflows/ci.yml", policy) is True
        assert is_protected_step1_to_9_path(".github/CODEOWNERS", policy) is True
        assert is_protected_step1_to_9_path("SECURITY.md", policy) is True

        # Prefixed secret, dict-form secret, and plaintext URI password must fail integration compose check
        bad_compose = {
            "services": {
                "postgres": {
                    "image": "postgres:16.4-alpine",
                    "environment": ["POSTGRES_PASSWORD=hardcoded_secret_val"],
                },
                "api": {
                    "image": "zonata/api:step10-rc",
                    "environment": {"GF_SECURITY_ADMIN_PASSWORD": "admin_plaintext"},
                },
                "worker": {
                    "image": "zonata/worker:step10-rc",
                    "environment": ["DATABASE_URL=postgresql://zonata_app:secret123@postgres:5432/db"],
                },
            }
        }
        res_comp = _check_compose_images_and_secrets(bad_compose, "test")
        assert len(res_comp["secret_leaks"]) >= 3

        # Gap register must surface unsigned fix requests while pending signatures
        gaps = collect_gap_rows(str(REPO_ROOT))
        assert any(g.category == "fix_lane" for g in gaps)

        # Path traversal and PENDING owner status must fail structural/strict checks
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "security" / "fix_requests").mkdir(parents=True)
            (root / "security" / "protected_paths_step10.yaml").write_text(
                yaml.safe_dump({
                    "protected_directories": ["core/"],
                    "protected_files": [],
                    "allowed_step10_paths": ["core/readiness/", "security/fix_requests/"],
                }),
                encoding="utf-8",
            )
            bad_doc = (
                "---\n"
                + yaml.safe_dump({
                    "fix_id": "fix-902",
                    "title": "Bad traversal & status",
                    "status": "IMPLEMENTED",
                    "protected_files": [
                        {
                            "path": "../../etc/passwd",
                            "pre_fix_sha256": "0" * 64,
                            "post_fix_sha256": "1" * 64,
                        }
                    ],
                    "failing_first_test": {"test_file": "t.py", "exit_code_before": 1, "observed_failure": "err"},
                    "minimal_diff": {"summary": "s", "lines_changed": 1},
                    "regression_before": {"command": "pytest", "passed": 1},
                    "regression_after": {"command": "pytest", "passed": 1, "failed": 0, "exit_code": 0},
                    "opencode_review": {"status": "APPROVED", "reviewer": "oc", "review_digest": "a" * 64},
                    "owner_signature": {"signed": True, "signer": "owner", "signature_digest": "b" * 64, "status": "PENDING_OWNER_SIGNATURE"},
                })
                + "---\n"
            )
            (root / "security" / "fix_requests" / "fix-902.md").write_text(bad_doc, encoding="utf-8")
            bad_res = validate_protected_changes(root, [], strict_signatures=True)
            assert bad_res["status"] == "FAIL"
            assert any("traversal" in e.lower() or "outside" in e.lower() for e in bad_res["errors"])
            assert any("owner_signature" in e for e in bad_res["errors"])
