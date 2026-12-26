"""Step 1 API route contract gate.

Captures the exact route surface of ``api_server.py`` (464 exact routes, 77
prefix routes) before splitting it into modular route handlers under
``core/api/routes/``. Any extracted route must still appear either in
``api_server.py`` or in ``core/api/routes/*.py`` so no endpoint is silently lost.
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
from typing import Dict, Set

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
BASELINE_PATH = REPO_ROOT / "tests" / "contracts" / "api_server_routes_baseline.json"
API_SERVER_PATH = REPO_ROOT / "api_server.py"
ROUTE_MODULES_DIR = REPO_ROOT / "core" / "api" / "routes"


def _extract_routes_from_source(src: str) -> Dict[str, Set[str]]:
    exact = set(re.findall(r'path\s*==\s*[\'"](/[^\'\"\s]*)[\'"]', src))
    for m in re.finditer(r'path\s+in\s*\(([^)]+)\)', src):
        for r in re.findall(r'[\'"](/[^\'\"\s]*)[\'"]', m.group(1)):
            exact.add(r)
    prefix = set(re.findall(r'path\.startswith\([\'"](/[^\'\"\s]*)[\'"]\)', src))
    return {"exact": exact, "prefix": prefix}


def _collect_current_routes() -> Dict[str, Set[str]]:
    combined_exact: Set[str] = set()
    combined_prefix: Set[str] = set()

    api_src = API_SERVER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(api_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "RoboAssistantRequestHandler":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name in (
                    "_do_GET",
                    "_do_POST",
                    "_do_PUT",
                    "_do_DELETE",
                    "_do_PATCH",
                ):
                    seg = ast.get_source_segment(api_src, item) or ""
                    found = _extract_routes_from_source(seg)
                    combined_exact |= found["exact"]
                    combined_prefix |= found["prefix"]

    if ROUTE_MODULES_DIR.is_dir():
        for py_file in sorted(ROUTE_MODULES_DIR.glob("*.py")):
            found = _extract_routes_from_source(py_file.read_text(encoding="utf-8"))
            combined_exact |= found["exact"]
            combined_prefix |= found["prefix"]

    return {"exact": combined_exact, "prefix": combined_prefix}


def test_api_server_route_baseline_has_no_lost_routes() -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    expected_exact: Set[str] = set()
    expected_prefix: Set[str] = set()
    for meta in baseline["methods"].values():
        expected_exact.update(meta["exact_routes"])
        expected_prefix.update(meta["prefix_routes"])

    current = _collect_current_routes()
    missing_exact = sorted(expected_exact - current["exact"])
    missing_prefix = sorted(expected_prefix - current["prefix"])

    assert not missing_exact, f"Lost exact routes during modular split: {missing_exact[:20]}"
    assert not missing_prefix, f"Lost prefix routes during modular split: {missing_prefix[:20]}"
    assert len(expected_exact) == baseline["exact_route_count"]
    assert len(expected_prefix) == baseline["prefix_route_count"]


def test_api_server_exposes_all_http_methods() -> None:
    api_src = API_SERVER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(api_src)
    found_methods: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "RoboAssistantRequestHandler":
            found_methods = {
                item.name
                for item in node.body
                if isinstance(item, ast.FunctionDef) and item.name.startswith("do_")
            }
    for required in ("do_GET", "do_POST", "do_PUT", "do_DELETE", "do_PATCH", "do_HEAD", "do_OPTIONS"):
        assert required in found_methods
