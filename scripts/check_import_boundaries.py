#!/usr/bin/env python3
"""Step 1 CI import-boundary checker.

Enforces architectural boundaries so modules cannot bypass ``core/ports/``
contracts, re-introduce deprecated model gateways into production paths, or
create back-imports from modular route handlers into ``api_server.py``.
"""

from __future__ import annotations

import ast
import pathlib
import sys
from typing import Iterable, List, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

DEPRECATED_MODEL_GATEWAYS = (
    "core.model_gateway",
    "core.model_gateway_v4",
    "core.model_router_v6",
    "core.cognitive_model_router",
)


def _iter_imported_modules(py_file: pathlib.Path) -> Iterable[Tuple[int, str]]:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.lineno, node.module


def _matches_prefix(mod: str, prefixes: Tuple[str, ...]) -> bool:
    return any(mod == p or mod.startswith(p + ".") for p in prefixes)


def check_boundaries(repo_root: pathlib.Path = REPO_ROOT) -> List[str]:
    violations: List[str] = []

    def _check_group(files: Iterable[pathlib.Path], forbidden: Tuple[str, ...], rule: str) -> None:
        for path in files:
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(repo_root).as_posix()
            for lineno, mod in _iter_imported_modules(path):
                if _matches_prefix(mod, forbidden):
                    violations.append(f"{rule}: {rel}:{lineno} imports forbidden module '{mod}'")

    # 1. core/ports/ must stay pure contracts (never depend on api_server or deprecated gateways)
    ports_dir = repo_root / "core" / "ports"
    if ports_dir.is_dir():
        _check_group(
            sorted(ports_dir.glob("*.py")),
            ("api_server",) + DEPRECATED_MODEL_GATEWAYS,
            "PORTS_PURITY",
        )

    # 2. Production paths must not import deprecated model gateways
    prod_files: List[pathlib.Path] = []
    api_server = repo_root / "api_server.py"
    if api_server.is_file():
        prod_files.append(api_server)
    for dname in ("core", "agent_factory", "zonata"):
        d = repo_root / dname
        if d.is_dir():
            for p in sorted(d.rglob("*.py")):
                rel = p.relative_to(repo_root).as_posix()
                if rel in {
                    "core/model_gateway.py",
                    "core/model_gateway_v4.py",
                    "core/model_router_v6.py",
                    "core/cognitive_model_router.py",
                }:
                    continue
                prod_files.append(p)
    _check_group(prod_files, DEPRECATED_MODEL_GATEWAYS, "DEPRECATED_GATEWAY")

    # 3. Modular route handlers must never back-import the monolith api_server.py
    routes_dir = repo_root / "core" / "api" / "routes"
    if routes_dir.is_dir():
        _check_group(sorted(routes_dir.rglob("*.py")), ("api_server",), "ROUTE_BACK_IMPORT")

    # 4. Industry packs must remain isolated from Kernel authority internals
    ind_dir = repo_root / "core" / "industry_packs"
    if ind_dir.is_dir():
        _check_group(
            sorted(ind_dir.rglob("*.py")),
            ("core.authority", "core.action_gateway", "api_server"),
            "INDUSTRY_KERNEL_BOUNDARY",
        )

    return violations


def main() -> int:
    violations = check_boundaries(REPO_ROOT)
    if violations:
        print(f"Import boundary check: FAIL ({len(violations)} violation(s))")
        for v in violations:
            print(f"  - {v}")
        return 1
    print("Import boundary check: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
