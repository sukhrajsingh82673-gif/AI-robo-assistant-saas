#!/usr/bin/env python3
"""
Step 11 Phase 0 Acceptance Tests — Baseline Report, Hash-Locked Dependency Groups,
Worker Images, Deploy-Branch Drift Gate, and Supply-Chain Register.
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

VALID_BASELINE_STATUSES = {
    "LIVE_VERIFIED",
    "PARTIAL",
    "SANDBOX",
    "NOT_CONFIGURED",
    "NOT_IMPLEMENTED",
    "BROKEN",
}


class TestStep11Phase0Deliverables:
    def test_01_step11_baseline_report_present_with_valid_statuses_and_f1_to_f15(self):
        report = REPO_ROOT / "docs" / "reports" / "STEP11_BASELINE.md"
        assert report.exists(), "docs/reports/STEP11_BASELINE.md is missing"
        text = report.read_text(encoding="utf-8")
        for idx in range(1, 16):
            assert f"F{idx}" in text, f"Missing F{idx} verification row in STEP11_BASELINE.md"

        # Extract Capability Table rows between '## 2.' or capability heading and next section
        in_cap = False
        statuses_seen = set()
        for line in text.splitlines():
            if line.startswith("## ") and "Capability" in line:
                in_cap = True
                continue
            if in_cap and line.startswith("## "):
                break
            if in_cap and line.startswith("|"):
                if not line.replace("|", "").replace("-", "").replace(":", "").strip():
                    continue
                cols = [c.strip() for c in line.strip("|").split("|")]
                if cols and cols[0].lower() in ("capability", "domain", "area"):
                    continue
                if len(cols) >= 2:
                    st = cols[1].strip("`* ")
                    assert st in VALID_BASELINE_STATUSES, f"Invalid status {st!r} in capability table"
                    statuses_seen.add(st)
        assert statuses_seen, "No capability table rows parsed in STEP11_BASELINE.md"

    def test_02_hash_locked_dependency_groups_all_exist_and_pinned(self):
        req_dir = REPO_ROOT / "requirements"
        groups = ["core.txt", "core-pydantic2.txt", "agents.txt", "durable.txt", "browser.txt", "connectors.txt"]
        pkg_re = re.compile(r"^[A-Za-z0-9_.-]+==[^\s\\]+(?:\s*;\s*[^\\]+)?\s*\\?$")
        hash_re = re.compile(r"^\s*--hash=sha256:[0-9a-f]{64}(\s*\\)?$")

        for g in groups:
            fpath = req_dir / g
            assert fpath.exists(), f"Missing dependency group lockfile: {fpath}"
            lines = [ln for ln in fpath.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            assert lines, f"Empty dependency group lockfile: {g}"
            pkg_count = 0
            hash_count = 0
            for ln in lines:
                if ln.lstrip().startswith("--hash="):
                    assert hash_re.match(ln), f"Malformed sha256 hash line in {g}: {ln}"
                    hash_count += 1
                else:
                    assert pkg_re.match(ln), f"Unpinned package spec in {g}: {ln}"
                    pkg_count += 1
            assert pkg_count >= 1
            assert hash_count >= pkg_count, f"Missing hashes in {g}: {hash_count} < {pkg_count}"

        assert "langgraph==" in (req_dir / "agents.txt").read_text(encoding="utf-8")
        assert "google-adk==" in (req_dir / "agents.txt").read_text(encoding="utf-8")
        assert "temporalio==" in (req_dir / "durable.txt").read_text(encoding="utf-8")
        assert "playwright==" in (req_dir / "browser.txt").read_text(encoding="utf-8")
        assert "mcp==" in (req_dir / "connectors.txt").read_text(encoding="utf-8")

    def test_03_separate_worker_dockerfiles_and_small_api_image(self):
        api_df = (REPO_ROOT / "docker" / "Dockerfile.api").read_text(encoding="utf-8")
        agent_df = (REPO_ROOT / "docker" / "Dockerfile.agent-worker").read_text(encoding="utf-8")
        browser_df = (REPO_ROOT / "docker" / "Dockerfile.browser-worker").read_text(encoding="utf-8")

        # API keeps only lean requirements.txt (no Playwright / ADK / LangGraph bloat)
        assert "playwright" not in api_df.lower()
        assert "langgraph" not in api_df.lower()
        for df in (api_df, agent_df, browser_df):
            assert "USER 10001:10001" in df
            assert ":latest" not in df
        assert "--require-hashes" in agent_df
        assert "agents.txt" in agent_df and "durable.txt" in agent_df and "connectors.txt" in agent_df
        assert "--require-hashes" in browser_df
        assert "browser.txt" in browser_df

    def test_04_deploy_branch_drift_check_fails_on_stale_render_branch_and_passes_when_aligned(self):
        script = REPO_ROOT / "scripts" / "check_deploy_drift.py"
        assert script.exists(), "scripts/check_deploy_drift.py missing"

        # Step 12 Phase 1: render.yaml now points at the release branch (main) and the gate must pass.
        render_cfg = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))
        assert render_cfg["services"][0]["branch"] == "main"

        pass_proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert pass_proc.returncode == 0, f"Expected PASS when aligned to main: {pass_proc.stdout} {pass_proc.stderr}"

        # The gate must still fail closed when a service points at a stale branch.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_render = pathlib.Path(tmp) / "render.yaml"
            patched = yaml.safe_load((REPO_ROOT / "render.yaml").read_text(encoding="utf-8"))
            patched["services"][0]["branch"] = "ui-redesign"
            tmp_render.write_text(yaml.safe_dump(patched, sort_keys=False), encoding="utf-8")
            fail_proc = subprocess.run(
                [sys.executable, str(script), "--render-file", str(tmp_render)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert fail_proc.returncode == 1, f"Expected drift failure for ui-redesign, got {fail_proc.returncode}: {fail_proc.stdout}"
            assert "behind" in fail_proc.stdout.lower()

    def test_05_third_party_licenses_records_step11_pinned_packages(self):
        lic_doc = (REPO_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
        for expected in ("langgraph", "google-adk", "temporalio", "playwright", "mcp", "1.2.24", "2.15.1", "1.37.0", "1.65.2", "2.3.0"):
            assert expected in lic_doc, f"Missing {expected} in THIRD_PARTY_LICENSES.md"
