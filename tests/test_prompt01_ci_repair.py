"""Fail-first regression suite for Prompt 01 CI repair items (Items 1-4)."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


class Prompt01CiRepairTests(unittest.TestCase):
    def test_01_browser_worker_dockerfile_installs_libatomic1(self):
        df = (REPO_ROOT / "docker" / "Dockerfile.browser-worker").read_text(encoding="utf-8")
        self.assertRegex(
            df,
            r"(?m)^\s*libatomic1\s*\\?$",
            "docker/Dockerfile.browser-worker must install libatomic1 so libatomic.so.1 exists for Chromium/Playwright",
        )

    def test_02_node_and_jsdom_versions_pinned_and_compatible(self):
        pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
        for section in ("dependencies", "devDependencies"):
            for name, ver in (pkg.get(section) or {}).items():
                self.assertFalse(
                    str(ver).startswith(("^", "~", ">", "<", "*")),
                    f"package.json {section}.{name} must be strictly pinned, got {ver!r}",
                )

        lock = json.loads((REPO_ROOT / "package-lock.json").read_text(encoding="utf-8"))
        jsdom_pkg = (lock.get("packages") or {}).get("node_modules/jsdom") or {}
        undici_pkg = (lock.get("packages") or {}).get("node_modules/undici") or {}
        self.assertEqual(pkg["devDependencies"]["jsdom"], jsdom_pkg.get("version"))
        # Locked jsdom@31 + undici@8 require Node >= 22.22.2 (zstd decompression support)
        self.assertIn("22.22", str((jsdom_pkg.get("engines") or {}).get("node", "")))
        self.assertIn("22.19", str((undici_pkg.get("engines") or {}).get("node", "")))

        for wf_rel in (
            ".github/workflows/ci-step11.yml",
            ".github/workflows/e2e-browser.yml",
        ):
            wf = (REPO_ROOT / wf_rel).read_text(encoding="utf-8")
            versions = re.findall(r"node-version:\s*['\"]?([0-9.]+)['\"]?", wf)
            self.assertTrue(versions, f"No node-version found in {wf_rel}")
            for ver in versions:
                major = int(ver.split(".")[0])
                self.assertGreaterEqual(
                    major,
                    22,
                    f"{wf_rel} sets node-version={ver!r}, incompatible with jsdom@{jsdom_pkg.get('version')} / undici@{undici_pkg.get('version')} zstd requirement",
                )
                self.assertRegex(
                    ver,
                    r"^(22|24)\.\d+\.\d+$",
                    f"{wf_rel} should pin exact Node 22/24 LTS version (got {ver!r})",
                )

    @unittest.skipUnless(
        shutil.which("node") and (REPO_ROOT / "node_modules" / "jsdom").is_dir(),
        "jsdom runtime is installed and exercised by the Step 11 CI job",
    )
    def test_03_jsdom_loads_cleanly_on_supported_node(self):
        proc = subprocess.run(
            ["node", "-e", "const { JSDOM } = require('jsdom'); const d = new JSDOM('<p>ok</p>'); console.log(d.window.document.querySelector('p').textContent);"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_04_controllers_never_report_real_without_connected_node_even_with_host_chromium_or_display(self):
        from core.coworker.controllers.browser_controller import GovernedBrowserController
        from core.coworker.controllers.computer_controller import GovernedComputerController

        with mock.patch("shutil.which", return_value="/usr/bin/chromium"):
            ctl = GovernedBrowserController("tnt_ci_host_chromium")
            res = ctl.execute_browser_action("click", selector="#btn-submit")
            self.assertEqual(
                res["reality_status"],
                "READY_FOR_NODE",
                f"Browser capability without a connected co-worker node must report READY_FOR_NODE, got: {res}",
            )
            self.assertEqual(res["provider"], "remote_browser_node")

        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}, clear=False):
            gui = GovernedComputerController("tnt_ci_host_display")
            res_gui = gui.execute_action("click", {"coordinates": [300, 200]})
            self.assertEqual(
                res_gui["reality_status"],
                "READY_FOR_NODE",
                f"GUI capability without a connected co-worker node must report READY_FOR_NODE, got: {res_gui}",
            )


if __name__ == "__main__":
    unittest.main()
