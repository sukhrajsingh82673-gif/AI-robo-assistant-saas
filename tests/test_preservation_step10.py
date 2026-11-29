"""
Step 10 Preservation Contract Test (Rule 85 Preservation Extension to Steps 1-9)
=============================================================================
Cryptographically verifies that all baseline files from Steps 1 through 9
remain intact against docs/baselines/STEP1-9_BASELINE.json (anchored at
step10-baseline / consolidated green main 4017ba8), and validates cumulative
preservation across Steps 1 to 9 plus protected_paths_step10.yaml.
"""

import hashlib
import json
import os
import pytest
import yaml


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_PATH = os.path.join(REPO_ROOT, "docs", "baselines", "STEP1-9_BASELINE.json")
POLICY_PATH = os.path.join(REPO_ROOT, "security", "protected_paths_step10.yaml")


@pytest.fixture(scope="module")
def baseline_data():
    assert os.path.exists(BASELINE_PATH), f"Baseline manifest missing: {BASELINE_PATH}"
    with open(BASELINE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


class TestStep10PreservationContract:
    """Verifies Steps 1-9 preservation contract and Rule 85 fix-lane boundaries."""

    def test_01_step9_baseline_manifest_exists_and_valid(self, baseline_data):
        """Verifies STEP1-9_BASELINE.json metadata, anchor tags, and Step 9 file coverage."""
        assert baseline_data.get("tag") == "step10-baseline"
        assert baseline_data.get("commit") == "4017ba8"
        assert baseline_data.get("step9_anchor_tag") == "step9-final"
        assert baseline_data.get("file_count", 0) >= 2350
        files = baseline_data.get("files", {})
        for expected in (
            "openapi_v9_public.json",
            "core/edge/gateway.py",
            "core/billing/port.py",
            "core/ledger/kernel.py",
            "migrations/pg/0035_step9_product_readiness.sql",
            "docs/baselines/STEP1-8_BASELINE.json",
        ):
            assert expected in files, f"Missing expected Step 1-9 baseline file: {expected}"

    def test_02_preservation_cryptographic_hashes(self, baseline_data):
        """Recomputes SHA-256 of every file in STEP1-9_BASELINE.json and verifies strict signature gate."""
        from core.evolution.preservation import PreservationViolationError
        from core.readiness.preservation import preservation_check

        # Rule 85: while fix-001..fix-005 remain unsigned, strict preservation_check MUST reject.
        with pytest.raises(PreservationViolationError, match="without signed fix-<id>"):
            preservation_check(repo_root=REPO_ROOT, include_cumulative=False, strict_signatures=True)

        # Pre-signoff builder structural check confirms zero tampering beyond registered fix requests.
        result = preservation_check(repo_root=REPO_ROOT, include_cumulative=False, strict_signatures=False)
        assert result["status"] == "PASS"
        assert result["verified_files"] >= 2350

    def test_03_mutation_check_altered_hash_fails(self, baseline_data, tmp_path):
        """Mutation test: altering one expected baseline hash triggers PreservationViolationError."""
        from core.evolution.preservation import PreservationViolationError
        from core.readiness.preservation import verify_baseline_manifest

        mutated = json.loads(json.dumps(baseline_data))
        sample_file = next(
            k for k in mutated["files"].keys()
            if not k.startswith("storage/") and k != "docs/reports/CAPABILITY_STATUS.md"
        )
        mutated["files"][sample_file] = "0" * 64
        tampered_path = tmp_path / "STEP1-9_TAMPERED.json"
        tampered_path.write_text(json.dumps(mutated), encoding="utf-8")

        with pytest.raises(PreservationViolationError):
            verify_baseline_manifest(REPO_ROOT, str(tampered_path))

    def test_04_protected_paths_step10_policy_and_namespaces(self):
        """Verifies protected_paths_step10.yaml governs Step 10 additive and fix-lane rules."""
        assert os.path.exists(POLICY_PATH), f"Missing {POLICY_PATH}"
        with open(POLICY_PATH, "r", encoding="utf-8") as f:
            policy = yaml.safe_load(f)

        assert policy.get("baseline_tag") == "step10-baseline"
        assert policy.get("baseline_commit") == "4017ba8"
        allowed = policy.get("allowed_step10_paths", [])
        assert "core/readiness/" in allowed
        assert "docs/reports/GAP_REGISTER.md" in allowed
        assert policy.get("enforcement", {}).get("require_signed_fix_request_for_protected") is True

    def test_05_cumulative_steps1_to_9_preservation_check(self):
        """Verifies preservation_check checks Steps 1-5, 1-6, 1-7, 1-8, and 1-9 baselines."""
        from core.readiness.preservation import preservation_check

        result = preservation_check(
            repo_root=REPO_ROOT,
            include_cumulative=True,
            strict_signatures=False,
        )
        assert result["status"] == "PASS"
        assert set(result["checked_baselines"]) == {
            "STEP1-5",
            "STEP1-6",
            "STEP1-7",
            "STEP1-8",
            "STEP1-9",
        }
