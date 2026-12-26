#!/usr/bin/env python3
"""Step 2 CI check: flag ungated outbound HTTP/network side effects outside approved adapters.

Allows outbound calls inside explicit gateway/safety/adapter modules and reports
any newly introduced ungated call sites. Fails with non-zero exit code when an
unallow-listed module invokes raw ``urllib.request.urlopen`` or ``requests.*``
without referencing ``ActionGateway`` / ``AuthorityGateway`` / ``net_safety`` /
``policy_engine_v2``.
"""

from __future__ import annotations

import ast
import pathlib
import sys
from typing import List, Set

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

# Approved adapter/gateway/safety path fragments
ALLOWED_PATH_FRAGMENTS = (
    "core/net_safety.py",
    "core/action_gateway.py",
    "core/llm/",
    "core/llm_runtime.py",
    "core/ports/",
    "core/adapters/",
    "core/connectors/",
    "core/webhooks/",
    "core/mcp/",
    "core/baseline/health.py",
    "core/browser/",
    "core/host/",
    "core/remote_view/",
    "core/vault_client.py",
    "core/status/",
    "core/company_setup/profile.py",
    "core/audit/siem_exporter.py",
    "core/billing/",
    "core/email",
    "core/auth.py",
    "core/api/",
    "tests/",
)

GATE_MARKERS = (
    "action_gateway",
    "authority_gateway",
    "net_safety",
    "policy_engine_v2",
    "killswitch",
    "safe_fetch",
    "validate_public_target",
    "assert_can_execute",
)


def _is_raw_outbound_call(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Attribute):
        attr = node.func.attr
        if attr == "urlopen":
            return "urlopen"
        if attr in ("post", "put", "delete", "patch"):
            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("requests", "httpx"):
                return f"{node.func.value.id}.{attr}"
    return None


def scan_outbound_side_effects(repo_root: pathlib.Path = REPO_ROOT) -> List[str]:
    findings: List[str] = []
    targets: List[pathlib.Path] = []
    if (repo_root / "core").is_dir():
        targets.extend(sorted((repo_root / "core").rglob("*.py")))
    for path in targets:
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(repo_root).as_posix()
        if any(frag in rel for frag in ALLOWED_PATH_FRAGMENTS):
            continue
        src = path.read_text(encoding="utf-8", errors="ignore")
        low = src.lower()
        if any(m in low for m in GATE_MARKERS):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                hit = _is_raw_outbound_call(node)
                if hit:
                    findings.append(f"UNGATED_OUTBOUND: {rel}:{node.lineno} calls {hit} without gateway/policy marker")
    return findings


def main() -> int:
    strict = "--report-only" not in sys.argv
    ratchet = "--ratchet" in sys.argv
    findings = scan_outbound_side_effects(REPO_ROOT)
    if ratchet:
        baseline_file = REPO_ROOT / "docs" / "security" / "STEP2_OUTBOUND_SIDE_EFFECT_BASELINE.txt"
        allowed_mods: Set[str] = set()
        if baseline_file.is_file():
            for ln in baseline_file.read_text(encoding="utf-8").splitlines():
                s = ln.strip()
                if s and not s.startswith("#"):
                    allowed_mods.add(s)
        new_findings = [
            f for f in findings if f.split(": ")[1].split(":")[0] not in allowed_mods
        ]
        if new_findings:
            print(f"Outbound side-effect ratchet: FAIL ({len(new_findings)} NEW ungated call(s))")
            for f in new_findings:
                print(f"  - {f}")
            return 1
        print(f"Outbound side-effect ratchet: PASS (0 new; {len(findings)} legacy call sites tracked in baseline)")
        return 0
    if findings:
        print(f"Outbound side-effect gate: {'FAIL' if strict else 'REPORT'} ({len(findings)} finding(s))")
        for f in findings[:40]:
            print(f"  - {f}")
        if len(findings) > 40:
            print(f"  ... and {len(findings) - 40} more")
        return 1 if strict else 0
    print("Outbound side-effect gate: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
