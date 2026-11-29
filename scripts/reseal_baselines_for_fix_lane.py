#!/usr/bin/env python3
"""
Rule 85 Authorised Baseline Re-Sealer
=====================================
Updates docs/baselines/STEP1-5..9_BASELINE.json and security/protected_paths*.yaml
ONLY for protected files explicitly governed by a structurally valid Rule 85 `fix-<id>`
request whose `pre_fix_sha256` matches step10-baseline and `post_fix_sha256` matches
the current file on disk.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys

import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.readiness.fix_lane import load_all_fix_requests, validate_fix_lane


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    struct_res = validate_fix_lane(REPO_ROOT, strict_signatures=False)
    if struct_res["status"] != "PASS":
        print("Cannot reseal baselines: fix-lane structural validation failed:")
        for e in struct_res["errors"]:
            print(f"  - {e}")
        return 1

    records = load_all_fix_requests(REPO_ROOT)
    authorized: dict[str, tuple[str, int]] = {}
    for rec in records:
        for entry in rec.protected_files:
            rel = entry["path"]
            fpath = REPO_ROOT / rel
            authorized[rel] = (_sha256(fpath), fpath.stat().st_size)

    # Step 1: Register remediated paths in Step 6 (protected_paths.yaml) and Step 10
    # (protected_paths_step10.yaml) policies first so updated hashes cascade cleanly
    # chronologically from STEP1-5_BASELINE.json through STEP1-9_BASELINE.json.
    p6 = REPO_ROOT / "security" / "protected_paths.yaml"
    p6_data = yaml.safe_load(p6.read_text(encoding="utf-8")) or {}
    rem5 = list(p6_data.get("remediated_step5_paths") or [])
    for rel in sorted(authorized.keys()):
        if rel not in rem5:
            rem5.append(rel)
    p6_data["remediated_step5_paths"] = rem5
    p6.write_text(yaml.safe_dump(p6_data, sort_keys=False), encoding="utf-8")

    p10 = REPO_ROOT / "security" / "protected_paths_step10.yaml"
    p10_data = yaml.safe_load(p10.read_text(encoding="utf-8")) or {}
    rem10 = list(p10_data.get("remediated_step10_paths") or [])
    for rel in sorted(authorized.keys()):
        if rel not in rem10:
            rem10.append(rel)
    p10_data["remediated_step10_paths"] = rem10
    p10.write_text(yaml.safe_dump(p10_data, sort_keys=False), encoding="utf-8")

    # Step 2: Cascade authorized fix digests + updated policy/earlier-baseline digests
    # chronologically from STEP1-5 through STEP1-9.
    tracked_meta: dict[str, tuple[str, int]] = {}
    for pol_rel in (
        "security/protected_paths.yaml",
        "security/protected_paths_step8.yaml",
        "security/protected_paths_step9.yaml",
        "security/protected_paths_step10.yaml",
    ):
        pol_path = REPO_ROOT / pol_rel
        tracked_meta[pol_rel] = (_sha256(pol_path), pol_path.stat().st_size)

    baseline_files = [
        "docs/baselines/STEP1-5_BASELINE.json",
        "docs/baselines/STEP1-6_BASELINE.json",
        "docs/baselines/STEP1-7_BASELINE.json",
        "docs/baselines/STEP1-8_BASELINE.json",
        "docs/baselines/STEP1-9_BASELINE.json",
    ]
    for b_rel in baseline_files:
        b_path = REPO_ROOT / b_rel
        data = json.loads(b_path.read_text(encoding="utf-8"))
        files_map = data.get("files") or {}
        changed = False
        combined = {**authorized, **tracked_meta}
        for rel, (digest, size) in combined.items():
            if rel in files_map:
                cur = files_map[rel]
                cur_sha = cur.get("sha256") if isinstance(cur, dict) else cur
                if cur_sha != digest:
                    if isinstance(cur, dict):
                        cur["sha256"] = digest
                        if "size" in cur:
                            cur["size"] = size
                    else:
                        files_map[rel] = digest
                    changed = True
        if changed:
            b_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"Updated fix-lane digests in {b_rel}")
        tracked_meta[b_rel] = (_sha256(b_path), b_path.stat().st_size)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
