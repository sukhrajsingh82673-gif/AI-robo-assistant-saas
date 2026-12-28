#!/usr/bin/env python3
"""CI Guard: forbid direct LLM HTTP completion/embedding calls outside core/ports/llm.py.

Scans ``api_server.py``, ``core/``, and ``agent_factory/`` (excluding
``core/ports/llm.py``, tests, and documentation). Fails with exit code 1 if any
module issues a direct HTTP call to a model completion or embedding endpoint
instead of routing through ``core.ports.llm.llm_gateway``.
"""

from __future__ import annotations

import pathlib
import re
import sys
from typing import List, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOWED_FILES = {
    "core/ports/llm.py",
    # Local Ollama model listing / health ping & registry discovery (no inference completion)
}

ENDPOINT_PAT = re.compile(
    r"(/v1/chat/completions|/chat/completions|:generateContent|(?<!/api)/v1/messages|/api/chat|/v1/embeddings)"
)
HTTP_CALL_PAT = re.compile(
    r"(urllib\.request\.urlopen|requests\.(post|put|request)|httpx\.(post|put|request)|\.post\()"
)
# Skip pure comments, docstrings, HTTP server route handlers (`if self.path ==`), and health pings
IGNORE_LINE_PAT = re.compile(r"^\s*#|if\s+self\.path\s*==|elif\s+self\.path\s*==|@app\.")


def scan_repo(root: pathlib.Path) -> List[Tuple[str, int, str]]:
    violations: List[Tuple[str, int, str]] = []
    targets: List[pathlib.Path] = []
    api_srv = root / "api_server.py"
    if api_srv.exists():
        targets.append(api_srv)
    for sub in ("core", "agent_factory"):
        d = root / sub
        if d.exists():
            targets.extend(sorted(d.rglob("*.py")))

    for path in targets:
        rel = path.relative_to(root).as_posix()
        if rel in ALLOWED_FILES or "__pycache__" in rel or "/tests/" in f"/{rel}":
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        # Look for endpoint literal within 18 lines of a direct HTTP call (same helper)
        in_docstring = False
        code_lines: List[Tuple[int, str]] = []
        for idx, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.count('"""') % 2 == 1:
                in_docstring = not in_docstring
                continue
            if in_docstring or IGNORE_LINE_PAT.search(line):
                continue
            code_lines.append((idx, line))

        for i, (ln_no, line) in enumerate(code_lines):
            if not ENDPOINT_PAT.search(line):
                continue
            window = code_lines[max(0, i - 4) : min(len(code_lines), i + 20)]
            for w_no, w_line in window:
                if HTTP_CALL_PAT.search(w_line):
                    violations.append((rel, ln_no, line.strip()[:140]))
                    break
    return violations


def main() -> int:
    violations = scan_repo(REPO_ROOT)
    if violations:
        print(f"Direct model HTTP call check: FAIL ({len(violations)} violation(s))")
        for rel, ln_no, snippet in violations:
            print(f"  - {rel}:{ln_no}: {snippet}")
        print("Route all LLM calls through core.ports.llm.llm_gateway.dispatch_http_completion().")
        return 1
    print("Direct model HTTP call check: PASS (0 direct model calls outside core/ports/llm.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
