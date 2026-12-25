#!/usr/bin/env python3
"""Mechanically verify that a fix request manifest matches the real git diff.

Checks:
  1. Every file in ``git diff --name-only <base>...<head>`` appears in the
     manifest (either YAML ``protected_files:`` or the ``## Complete Diff Manifest``
     table).
  2. Every file listed in the ``## Complete Diff Manifest`` table appears in the
     real git diff (no stale or extra entries).
  3. Every non-self-referential entry in ``## Complete Diff Manifest`` has a
     ``post_fix_sha256`` matching the file contents at ``<head>`` (or disk when
     ``--worktree`` is set), and a ``pre_fix_sha256`` matching ``<base>``
     (or the special baseline note when a file has two hashes shown).
  4. Self-referential files (``security/fix_requests/fix-<id>.md`` and
     ``security/fix_requests/TRACKER.md``) must be explicitly marked as
     ``self-referential`` rather than carrying a fake hash.

Exit code 0 = PASS, 1 = FAIL.
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import subprocess
import sys
from typing import Dict, List, Set, Tuple

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ZERO_SHA = "0" * 64


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git_bytes(repo_root: pathlib.Path, ref: str, rel_path: str) -> bytes | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=str(repo_root),
        capture_output=True,
    )
    return proc.stdout if proc.returncode == 0 else None


def _git_diff_files(repo_root: pathlib.Path, base: str, head: str, include_worktree: bool) -> List[str]:
    if include_worktree:
        committed = subprocess.run(
            ["git", "diff", "--name-only", f"{base}...HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        tracked = subprocess.run(
            ["git", "diff", "--name-only", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        return sorted({p.strip() for p in committed + tracked + untracked if p.strip()})

    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def parse_manifest_table(text: str) -> Dict[str, Tuple[str, str]]:
    """Parse ``## Complete Diff Manifest`` markdown rows -> {path: (pre_cell, post_cell)}."""
    match = re.search(r"^##\s+Complete Diff Manifest\s*$", text, re.M)
    if not match:
        return {}
    section = text[match.end() :]
    next_heading = re.search(r"^##\s+", section, re.M)
    if next_heading:
        section = section[: next_heading.start()]

    rows: Dict[str, Tuple[str, str]] = {}
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) < 3:
            continue
        m_path = re.fullmatch(r"`([^`]+)`", cols[0])
        if not m_path:
            continue
        rows[m_path.group(1)] = (cols[1], cols[2])
    return rows


def check_manifest_vs_diff(
    repo_root: pathlib.Path,
    fix_rel_path: str,
    base: str = "origin/main",
    head: str = "HEAD",
    include_worktree: bool = False,
) -> List[str]:
    """Return a list of violation strings (empty means PASS)."""
    errors: List[str] = []
    fix_path = repo_root / fix_rel_path
    if not fix_path.exists():
        return [f"MISSING_FIX_FILE: {fix_rel_path}"]

    if include_worktree:
        fix_text = fix_path.read_text(encoding="utf-8")
    else:
        raw = _git_bytes(repo_root, head, fix_rel_path)
        if raw is None:
            return [f"FIX_FILE_NOT_IN_HEAD: {fix_rel_path} not found at {head}"]
        fix_text = raw.decode("utf-8")

    diff_files = _git_diff_files(repo_root, base, head, include_worktree=include_worktree)
    diff_set: Set[str] = set(diff_files)

    yaml_paths = set(re.findall(r"^\s*-\s*path:\s*['\"]?([^'\"\n]+?)['\"]?\s*$", fix_text, re.M))
    table_rows = parse_manifest_table(fix_text)

    if not table_rows:
        errors.append(f"MISSING_SECTION: {fix_rel_path} lacks a '## Complete Diff Manifest' table")
        return errors

    manifest_set = set(table_rows.keys())

    missing_in_manifest = sorted(diff_set - manifest_set)
    extra_in_manifest = sorted(manifest_set - diff_set)
    for rel in missing_in_manifest:
        errors.append(f"MISSING_FROM_MANIFEST: {rel} is in diff ({base}...{head}) but absent from {fix_rel_path}")
    for rel in extra_in_manifest:
        errors.append(f"EXTRA_IN_MANIFEST: {rel} is in {fix_rel_path} manifest but absent from diff ({base}...{head})")

    missing_from_combined = sorted(yaml_paths - manifest_set)
    for rel in missing_from_combined:
        errors.append(f"YAML_NOT_IN_MANIFEST_TABLE: {rel} is in protected_files but missing from table")

    self_ref_candidates = {fix_rel_path, "security/fix_requests/TRACKER.md"}

    for rel in sorted(manifest_set & diff_set):
        pre_cell, post_cell = table_rows[rel]
        if rel in self_ref_candidates:
            if "self-referential" not in post_cell.lower():
                errors.append(
                    f"SELF_REF_NOT_LABELLED: {rel} must be explicitly labelled 'self-referential' in post-hash column"
                )
            continue

        pre_hashes = re.findall(r"`([0-9a-f]{64})`", pre_cell)
        post_hashes = re.findall(r"`([0-9a-f]{64})`", post_cell)

        base_bytes = _git_bytes(repo_root, base, rel)
        expected_pre = _sha256_bytes(base_bytes) if base_bytes is not None else _ZERO_SHA
        if expected_pre not in pre_hashes:
            errors.append(
                f"PRE_HASH_MISMATCH: {rel} expected origin hash {expected_pre[:12]} in pre-hash column, got {pre_cell}"
            )

        if include_worktree:
            target = repo_root / rel
            actual_post = _sha256_bytes(target.read_bytes()) if target.exists() else _ZERO_SHA
        else:
            head_bytes = _git_bytes(repo_root, head, rel)
            actual_post = _sha256_bytes(head_bytes) if head_bytes is not None else _ZERO_SHA

        if not post_hashes or post_hashes[0] != actual_post:
            errors.append(
                f"POST_HASH_MISMATCH: {rel} expected {actual_post[:12]}, got {post_cell}"
            )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify fix manifest matches git diff exactly.")
    parser.add_argument("--fix", required=True, help="Repo-relative path to security/fix_requests/fix-<id>.md")
    parser.add_argument("--base", default="origin/main", help="Git base ref (default: origin/main)")
    parser.add_argument("--head", default="HEAD", help="Git head ref (default: HEAD)")
    parser.add_argument("--worktree", action="store_true", help="Compare against uncommitted working tree too")
    parser.add_argument("--repo-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    args = parser.parse_args()

    errors = check_manifest_vs_diff(
        repo_root=pathlib.Path(args.repo_root),
        fix_rel_path=args.fix,
        base=args.base,
        head=args.head,
        include_worktree=args.worktree,
    )
    if errors:
        print(f"Fix manifest check: FAIL ({len(errors)} error(s))")
        for err in errors:
            print(f"  - {err}")
        return 1
    print(f"Fix manifest check: PASS ({args.fix} matches {args.base}...{args.head})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
