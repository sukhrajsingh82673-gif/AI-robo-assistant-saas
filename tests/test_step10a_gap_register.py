"""
Step 10A Acceptance Tests: Department Capability Status & Data-Driven Gap Register
================================================================================
Verifies:
1. DEPARTMENT_CAPABILITY_STATUS.md generates deterministically from department/pack/workflow data.
2. GAP_REGISTER.md regenerates identically byte-for-byte from repository data sources.
3. Every non-live item across capabilities, departments, industries, connectors, jurisdictions,
   security exposure, draft ACR, pilot readiness, and Step 1-9 reports is captured with required columns.
4. Mutation/Acceptance: seeding a NOT_CONFIGURED capability includes it in the generated register.
5. Mutation/Acceptance: a row with no clearing action raises GapValidationError and fails generation.
"""

import os
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPT_STATUS_PATH = os.path.join(REPO_ROOT, "docs", "reports", "DEPARTMENT_CAPABILITY_STATUS.md")
GAP_REGISTER_PATH = os.path.join(REPO_ROOT, "docs", "reports", "GAP_REGISTER.md")


class TestStep10aGapRegister:
    """Acceptance tests for Step 10A generated truth tables and Gap Register."""

    def test_01_department_capability_status_generated_and_deterministic(self):
        """Verifies DEPARTMENT_CAPABILITY_STATUS.md exists, matches generator, and reports adapter gaps."""
        from core.readiness.department_status import generate_department_status_markdown

        assert os.path.isfile(DEPT_STATUS_PATH), "DEPARTMENT_CAPABILITY_STATUS.md must exist"
        run1 = generate_department_status_markdown(repo_root=REPO_ROOT)
        run2 = generate_department_status_markdown(repo_root=REPO_ROOT)
        assert run1 == run2, "Department capability status must regenerate deterministically"

        with open(DEPT_STATUS_PATH, "r", encoding="utf-8") as f:
            on_disk = f.read()
        assert on_disk == run1, "On-disk DEPARTMENT_CAPABILITY_STATUS.md differs from generator output"

        for dept_code in ("FIN", "SALES", "SUPPORT", "MKT", "HR", "OPS", "SCM", "RND", "LEGAL", "BI"):
            assert dept_code in on_disk
        assert "TwentyCrmAdapter" in on_disk
        assert "ChatwootAdapter" in on_disk
        assert "SANDBOX" in on_disk or "PARTIAL" in on_disk
        assert "Production `DepartmentBasePort` Implementations:** 0" in on_disk
        assert "found 0 non-test adopters" in on_disk

    def test_02_gap_register_regenerates_identically_from_data(self):
        """Acceptance 1: GAP_REGISTER.md regenerates byte-for-byte identically and matches disk."""
        from core.readiness.gap_register import generate_gap_register_markdown

        assert os.path.isfile(GAP_REGISTER_PATH), "GAP_REGISTER.md must exist"
        md1 = generate_gap_register_markdown(repo_root=REPO_ROOT)
        md2 = generate_gap_register_markdown(repo_root=REPO_ROOT)
        assert md1 == md2, "Gap register did not regenerate identically"

        with open(GAP_REGISTER_PATH, "r", encoding="utf-8") as f:
            on_disk = f.read()
        assert on_disk == md1, "Committed docs/reports/GAP_REGISTER.md is stale vs generator output"

    def test_03_gap_register_covers_all_sources_and_validates_schema(self):
        """Verifies every required source category and strict column contract is present."""
        from core.readiness.gap_register import collect_gap_rows, VALID_OWNERS

        rows = collect_gap_rows(repo_root=REPO_ROOT)
        assert len(rows) >= 50, f"Expected comprehensive non-live coverage, got {len(rows)} rows"

        categories = {r.category for r in rows}
        for expected_cat in (
            "capability",
            "department",
            "industry_overlay",
            "connector",
            "jurisdiction",
            "step_report",
            "external_audit",
            "security_exposure",
            "operations_soak",
        ):
            assert expected_cat in categories, f"Missing category {expected_cat} in gap register"

        items_text = " ".join(r.item.lower() for r in rows)
        assert "browser" in items_text
        assert "desktop_control" in items_text
        assert "workflow_engine" in items_text
        assert "public" in items_text
        assert "step2" in items_text or "d25b13b" in items_text or "action_gateway" in items_text

        for r in rows:
            assert r.item.strip()
            assert r.category.strip()
            assert r.source.strip()
            assert os.path.exists(os.path.join(REPO_ROOT, r.source)), f"Dangling source reference: {r.source}"
            assert r.status.strip()
            assert r.clearing_action.strip(), f"Missing clearing_action on {r.item}"
            assert r.owner in VALID_OWNERS, f"Invalid owner {r.owner} on {r.item}"
            assert isinstance(r.blocking, bool)
            assert r.blocking_reason.strip(), f"Missing blocking_reason on {r.item}"
            assert len(r.target_date) == 10 and r.target_date[4] == "-" and r.target_date[7] == "-"

    def test_04_seeded_not_configured_capability_appears(self, tmp_path):
        """Acceptance 2: seeding a NOT_CONFIGURED capability surfaces it in GAP_REGISTER.md."""
        from core.readiness.gap_register import generate_gap_register_markdown

        seeded_cap = tmp_path / "CAPABILITY_STATUS.md"
        seeded_cap.write_text(
            "# Capability Table\n\n"
            "| Capability | Reality Status | Plain Language | Provider | Provider Ref | Latency (ms) | Sandbox | Details / Error |\n"
            "|:---|:---|:---|:---|:---|:---|:---|:---|\n"
            "| `quantum_attestation_hardware` | **NOT_CONFIGURED** | Not Connected | `none` | `-` | 0.00 | No | No HSM endpoint configured |\n",
            encoding="utf-8",
        )

        md = generate_gap_register_markdown(
            repo_root=REPO_ROOT,
            capability_status_path=str(seeded_cap),
        )
        assert "quantum_attestation_hardware" in md
        assert "NOT_CONFIGURED" in md

    def test_05_row_without_clearing_action_fails_generation(self):
        """Acceptance 3: a GapRow with empty clearing_action raises GapValidationError."""
        from core.readiness.gap_register import GapRow, GapValidationError, validate_gap_rows

        bad_row = GapRow(
            item="seeded_broken_gap",
            category="capability",
            source="CAPABILITY_STATUS.md",
            status="NOT_CONFIGURED",
            clearing_action="   ",
            owner="owner",
            blocking=True,
            blocking_reason="Missing config",
            target_date="2026-12-15",
        )
        with pytest.raises(GapValidationError):
            validate_gap_rows([bad_row])

        bad_cat = GapRow(
            item="seeded_missing_cat",
            category=" ",
            source="docs/reports/CAPABILITY_STATUS.md",
            status="NOT_CONFIGURED",
            clearing_action="Configure endpoint",
            owner="owner",
            blocking=True,
            blocking_reason="Missing config",
            target_date="2026-12-15",
        )
        with pytest.raises(GapValidationError):
            validate_gap_rows([bad_cat])

        bad_src = GapRow(
            item="seeded_missing_src",
            category="capability",
            source="",
            status="NOT_CONFIGURED",
            clearing_action="Configure endpoint",
            owner="owner",
            blocking=True,
            blocking_reason="Missing config",
            target_date="2026-12-15",
        )
        with pytest.raises(GapValidationError):
            validate_gap_rows([bad_src])
