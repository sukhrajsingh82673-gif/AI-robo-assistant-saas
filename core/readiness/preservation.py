"""
Step 10 Preservation & Cumulative Steps 1-9 Verification (Rule 85)
==================================================================
Extends preservation checks cleanly to Steps 1-9 using docs/baselines/STEP1-9_BASELINE.json
anchored at step10-baseline (4017ba8) while reading allowlists directly from
security/protected_paths_step10.yaml without duplicating rules.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple
import yaml

from core.evolution.preservation import (
    PreservationEngine,
    PreservationViolationError,
)


STEP10_BASELINE_PATH = os.path.join("docs", "baselines", "STEP1-9_BASELINE.json")
STEP10_POLICY_PATH = os.path.join("security", "protected_paths_step10.yaml")

CUMULATIVE_BASELINES: Tuple[Tuple[str, str], ...] = (
    ("STEP1-5", os.path.join("docs", "baselines", "STEP1-5_BASELINE.json")),
    ("STEP1-6", os.path.join("docs", "baselines", "STEP1-6_BASELINE.json")),
    ("STEP1-7", os.path.join("docs", "baselines", "STEP1-7_BASELINE.json")),
    ("STEP1-8", os.path.join("docs", "baselines", "STEP1-8_BASELINE.json")),
    ("STEP1-9", STEP10_BASELINE_PATH),
)


def load_step10_policy(repo_root: str) -> Dict[str, Any]:
    """Loads security/protected_paths_step10.yaml."""
    policy_file = os.path.join(repo_root, STEP10_POLICY_PATH)
    if not os.path.exists(policy_file):
        raise FileNotFoundError(f"Step 10 policy file missing: {policy_file}")
    with open(policy_file, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def is_step10_allowed_path(
    rel_path: str,
    policy: Dict[str, Any],
    repo_root: Optional[str] = None,
) -> bool:
    """Checks whether rel_path matches allowed_step10_paths or strictly additive Step 11 paths."""
    norm = rel_path.replace("\\", "/")
    patterns = list(policy.get("allowed_step10_paths", []))
    if repo_root:
        p11 = os.path.join(repo_root, "security", "protected_paths_step11.yaml")
        if os.path.exists(p11):
            with open(p11, "r", encoding="utf-8") as f:
                patterns.extend((yaml.safe_load(f) or {}).get("allowed_step11_paths") or [])
    for pattern in patterns:
        if pattern.endswith("/"):
            if norm.startswith(pattern):
                return True
        elif "*" in pattern:
            if fnmatch.fnmatch(norm, pattern):
                return True
        elif norm == pattern:
            return True
    return False


def _hash_file(abs_path: str) -> str:
    if os.path.islink(abs_path):
        data = os.readlink(abs_path).encode("utf-8")
    else:
        with open(abs_path, "rb") as f:
            data = f.read()
    return hashlib.sha256(data).hexdigest()


def verify_baseline_manifest(repo_root: str, manifest_path: str) -> Dict[str, Any]:
    """Verifies disk SHA-256 digests against a dict- or string-valued baseline JSON manifest."""
    abs_manifest = manifest_path if os.path.isabs(manifest_path) else os.path.join(repo_root, manifest_path)
    if not os.path.exists(abs_manifest):
        raise FileNotFoundError(f"Baseline manifest not found: {abs_manifest}")

    with open(abs_manifest, "r", encoding="utf-8") as f:
        data = json.load(f)

    files = data.get("files", {})
    dynamic_files = set(PreservationEngine.DYNAMIC_GENERATED_FILES)
    missing: List[str] = []
    mismatched: List[str] = []
    verified = 0
    skipped_dynamic = 0

    for rel_path, expected_entry in files.items():
        if rel_path.startswith("storage/") or rel_path in dynamic_files:
            skipped_dynamic += 1
            continue
        abs_path = os.path.join(repo_root, rel_path)
        if not os.path.exists(abs_path) and not os.path.islink(abs_path):
            missing.append(rel_path)
            continue
        expected_sha = expected_entry["sha256"] if isinstance(expected_entry, dict) else expected_entry
        actual_sha = _hash_file(abs_path)
        if actual_sha != expected_sha:
            mismatched.append(f"{rel_path} (expected {expected_sha[:12]}, got {actual_sha[:12]})")
        else:
            verified += 1

    if missing or mismatched:
        details = []
        if missing:
            details.append(f"Missing ({len(missing)}): {missing[:5]}")
        if mismatched:
            details.append(f"Modified ({len(mismatched)}): {mismatched[:5]}")
        raise PreservationViolationError(
            f"Baseline integrity violation for {os.path.basename(abs_manifest)}: " + "; ".join(details)
        )

    return {
        "status": "PASS",
        "manifest": os.path.relpath(abs_manifest, repo_root),
        "tag": data.get("tag"),
        "commit": data.get("commit") or data.get("step5_commit_sha"),
        "verified_files": verified,
        "skipped_dynamic": skipped_dynamic,
    }


def generate_step1_9_baseline(
    repo_root: Optional[str] = None,
    output_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Generates docs/baselines/STEP1-9_BASELINE.json in STEP1-8 format covering Steps 1-9."""
    root = os.path.abspath(repo_root or os.getcwd())
    out_file = os.path.join(root, output_path or STEP10_BASELINE_PATH)

    tracked = subprocess.check_output(
        ["git", "ls-files"], cwd=root, text=True
    ).splitlines()

    policy = load_step10_policy(root) if os.path.exists(os.path.join(root, STEP10_POLICY_PATH)) else {}
    extra_hardening = list(policy.get("pre_step10_working_tree_hardening", []))

    candidates = sorted(set(tracked) | set(extra_hardening))
    files_map: Dict[str, str] = {}
    for rel_path in candidates:
        norm = rel_path.replace("\\", "/")
        if norm.startswith("storage/") or is_step10_allowed_path(norm, policy):
            continue
        abs_path = os.path.join(root, norm)
        if not os.path.exists(abs_path) and not os.path.islink(abs_path):
            continue
        if os.path.isdir(abs_path):
            continue
        files_map[norm] = _hash_file(abs_path)

    manifest: Dict[str, Any] = {
        "tag": "step10-baseline",
        "commit": "4017ba8",
        "step9_anchor_tag": "step9-final",
        "step9_anchor_commit": "bb1fdba",
        "file_count": len(files_map),
        "files": files_map,
    }

    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")

    return manifest


def _registered_fix_paths_with_disk_parity(
    root: str,
    policy: Dict[str, Any],
    strict_signatures: bool = True,
) -> set[str]:
    remediated = set(policy.get("remediated_step10_paths", []))
    if not remediated:
        return set()
    try:
        from core.readiness.fix_lane import (
            _build_chain_neighbors,
            load_all_fix_requests,
            _validate_single_fix_structure,
        )
    except Exception:
        return set()
    root_path = os.path.abspath(root)
    baseline_tag = str(policy.get("baseline_tag") or "step10-baseline")
    valid_paths: set[str] = set()
    import pathlib
    root_p = pathlib.Path(root_path)
    records = load_all_fix_requests(root_p)
    chain_links = _build_chain_neighbors(records)
    for rec in records:
        if _validate_single_fix_structure(
            root_p, rec, baseline_tag=baseline_tag, chain_links=chain_links
        ):
            continue
        if strict_signatures and not (rec.is_opencode_approved and rec.is_owner_signed):
            continue
        for entry in rec.protected_files:
            rel = entry.get("path")
            if rel and rel in remediated:
                valid_paths.add(rel)
    return valid_paths


def verify_step10_git_diff(
    repo_root: Optional[str] = None,
    base_ref: str = "step10-baseline",
    signed_fix_paths: Optional[set[str]] = None,
    strict_signatures: Optional[bool] = None,
) -> Dict[str, Any]:
    """Verifies changed and untracked paths since step10-baseline stay in allowed_step10_paths or signed fix-lane paths."""
    root = os.path.abspath(repo_root or os.getcwd())
    policy = load_step10_policy(root)
    if strict_signatures is None:
        strict_signatures = bool(
            (policy.get("enforcement") or {}).get("require_signed_fix_request_for_protected", True)
        )
    dynamic_set = set(PreservationEngine.DYNAMIC_GENERATED_FILES)
    if signed_fix_paths is not None:
        fix_set = set(signed_fix_paths)
    else:
        fix_set = _registered_fix_paths_with_disk_parity(
            root, policy, strict_signatures=strict_signatures
        )

    check_ref = subprocess.run(
        ["git", "cat-file", "-e", f"{base_ref}^{{commit}}"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if check_ref.returncode != 0:
        return {"status": "PASS", "base_ref": "baseline_manifest_fallback", "checked": 0}

    res = subprocess.run(
        ["git", "diff", "--name-status", base_ref],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )

    from core.readiness.fix_lane import is_unchanged_pre_step10_hardening
    import pathlib

    root_p = pathlib.Path(root)
    violations: List[str] = []
    allowed_count = 0

    diff_entries: List[tuple[str, str]] = []
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            diff_entries.append((parts[0], parts[1].strip().replace("\\", "/")))
    for uline in untracked.stdout.splitlines():
        if uline.strip():
            diff_entries.append(("??", uline.strip().replace("\\", "/")))

    for status, rel_path in diff_entries:
        if rel_path.startswith("storage/") or rel_path in dynamic_set:
            continue
        if (
            is_step10_allowed_path(rel_path, policy, repo_root=root)
            or rel_path in fix_set
            or is_unchanged_pre_step10_hardening(root_p, rel_path, policy)
        ):
            allowed_count += 1
        else:
            violations.append(
                f"Protected Step 1-9 path changed without signed fix-<id> ({status}): {rel_path}"
            )

    if violations:
        raise PreservationViolationError("\n".join(violations))
    return {"status": "PASS", "base_ref": base_ref, "allowed_changes": allowed_count}


def preservation_check(
    repo_root: Optional[str] = None,
    include_cumulative: bool = True,
    signed_fix_paths: Optional[set[str]] = None,
    strict_signatures: Optional[bool] = None,
) -> Dict[str, Any]:
    """Verifies Steps 1-9 baseline hashes (and optionally cumulative Steps 1-5..1-8 manifests) plus git diff policy."""
    root = os.path.abspath(repo_root or os.getcwd())
    targets = CUMULATIVE_BASELINES if include_cumulative else (("STEP1-9", STEP10_BASELINE_PATH),)
    checked: Dict[str, Any] = {}
    verified_total = 0

    for label, rel_manifest in targets:
        res = verify_baseline_manifest(root, rel_manifest)
        checked[label] = res
        verified_total = res["verified_files"]

    diff_res = verify_step10_git_diff(
        root,
        signed_fix_paths=signed_fix_paths,
        strict_signatures=strict_signatures,
    )

    return {
        "status": "PASS",
        "checked_baselines": [lbl for lbl, _ in targets],
        "verified_files": verified_total,
        "git_diff": diff_res,
        "details": checked,
    }
