"""
Step 10B Rule 85 Fix Lane Engine & Change-Request Validator.
Enforces:
- Protected Step 1-9 files cannot be modified without a valid Rule 85 fix-<id> request.
- Every fix-<id> request must include failing-first test proof, minimal diff SHA-256
  hashes matching disk, before/after Step 1-9 regression results, independent OpenCode
  review sign-off, and Owner signature.
"""

from __future__ import annotations

import fnmatch
import hashlib
import pathlib
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import yaml

FIX_ID_RE = re.compile(r"^fix-\d{3}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class FixLaneViolationError(RuntimeError):
    """Raised when protected files are modified without a valid Rule 85 fix request."""


@dataclass
class FixRequestRecord:
    fix_id: str
    title: str
    status: str
    path: str
    protected_files: List[Dict[str, str]]
    failing_first_test: Dict[str, Any]
    minimal_diff: Dict[str, Any]
    regression_before: Dict[str, Any]
    regression_after: Dict[str, Any]
    opencode_review: Dict[str, Any]
    owner_signature: Dict[str, Any]
    internal_reviewer_audit: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_opencode_approved(self) -> bool:
        status = str(self.opencode_review.get("status", "")).upper()
        reviewer = self.opencode_review.get("reviewer")
        digest = str(self.opencode_review.get("review_digest") or "")
        return (
            status == "APPROVED"
            and bool(reviewer)
            and bool(SHA256_RE.match(digest))
        )

    @property
    def is_owner_signed(self) -> bool:
        signed = bool(self.owner_signature.get("signed"))
        signer = self.owner_signature.get("signer")
        digest = str(self.owner_signature.get("signature_digest") or "")
        status = str(self.owner_signature.get("status") or "APPROVED").upper()
        return (
            signed
            and bool(signer)
            and bool(SHA256_RE.match(digest))
            and status in ("APPROVED", "SIGNED")
        )


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_sha256_at_ref(repo_root: pathlib.Path, ref: str, rel_path: str) -> Optional[str]:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=str(repo_root),
        capture_output=True,
    )
    if proc.returncode != 0:
        return None
    return hashlib.sha256(proc.stdout).hexdigest()


def _parse_frontmatter(md_text: str) -> Dict[str, Any]:
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FixLaneViolationError("Fix request missing opening YAML frontmatter '---'")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise FixLaneViolationError("Fix request missing closing YAML frontmatter '---'")
    raw = "\n".join(lines[1:end_idx])
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise FixLaneViolationError("Fix request frontmatter must parse as a YAML mapping")
    return data


def load_fix_request(path: pathlib.Path) -> FixRequestRecord:
    data = _parse_frontmatter(path.read_text(encoding="utf-8"))
    fix_id = str(data.get("fix_id", "")).strip()
    if not FIX_ID_RE.match(fix_id) or fix_id != path.stem:
        raise FixLaneViolationError(
            f"Fix ID '{fix_id}' must match filename stem '{path.stem}' and pattern fix-NNN"
        )
    return FixRequestRecord(
        fix_id=fix_id,
        title=str(data.get("title", "")).strip(),
        status=str(data.get("status", "")).strip(),
        path=path.name,
        protected_files=list(data.get("protected_files") or []),
        failing_first_test=dict(data.get("failing_first_test") or {}),
        minimal_diff=dict(data.get("minimal_diff") or {}),
        regression_before=dict(data.get("regression_before") or {}),
        regression_after=dict(data.get("regression_after") or {}),
        opencode_review=dict(data.get("opencode_review") or {}),
        owner_signature=dict(data.get("owner_signature") or {}),
        internal_reviewer_audit=dict(data.get("internal_reviewer_audit") or {}),
    )


def load_all_fix_requests(repo_root: pathlib.Path) -> List[FixRequestRecord]:
    fix_dir = repo_root / "security" / "fix_requests"
    if not fix_dir.exists():
        return []
    records: List[FixRequestRecord] = []
    for path in sorted(fix_dir.glob("fix-*.md")):
        if path.name == "FIX_REQUEST_TEMPLATE.md":
            continue
        records.append(load_fix_request(path))
    return records


def _load_step10_policy(repo_root: pathlib.Path) -> Dict[str, Any]:
    policy_path = repo_root / "security" / "protected_paths_step10.yaml"
    if not policy_path.exists():
        raise FixLaneViolationError(f"Missing policy file: {policy_path}")
    data = yaml.safe_load(policy_path.read_text(encoding="utf-8")) or {}
    return data


def _matches_any(rel_path: str, patterns: List[str]) -> bool:
    for pat in patterns:
        if pat.endswith("/") and rel_path.startswith(pat):
            return True
        if "*" in pat and fnmatch.fnmatch(rel_path, pat):
            return True
        if rel_path == pat:
            return True
    return False


def _load_step11_allowed(repo_root: Optional[pathlib.Path]) -> List[str]:
    if repo_root is None:
        return []
    p11 = repo_root / "security" / "protected_paths_step11.yaml"
    if not p11.exists():
        return []
    data = yaml.safe_load(p11.read_text(encoding="utf-8")) or {}
    return list(data.get("allowed_step11_paths") or [])


def is_protected_step1_to_9_path(
    rel_path: str,
    policy: Dict[str, Any],
    repo_root: Optional[pathlib.Path] = None,
) -> bool:
    """Returns True if `rel_path` belongs to the frozen Step 1-9 protected surface."""
    allowed = list(policy.get("allowed_step10_paths") or []) + _load_step11_allowed(repo_root)
    if _matches_any(rel_path, allowed):
        return False
    protected_dirs = list(policy.get("protected_directories") or [])
    protected_files = list(policy.get("protected_files") or [])
    return _matches_any(rel_path, protected_dirs) or _matches_any(rel_path, protected_files)


def is_unchanged_pre_step10_hardening(
    repo_root: pathlib.Path, rel_path: str, policy: Dict[str, Any]
) -> bool:
    """Accepts listed pre-Step-10A carry-forward paths ONLY if unmodified since commit 417723e (or pure fix-lane reseal)."""
    pre_hardening = set(policy.get("pre_step10_working_tree_hardening") or [])
    if rel_path not in pre_hardening:
        return False
    step10a_ref = str(policy.get("step10a_commit") or "417723e")
    has_ref = subprocess.run(
        ["git", "cat-file", "-e", f"{step10a_ref}^{{commit}}"],
        cwd=str(repo_root),
        capture_output=True,
    ).returncode == 0
    if not has_ref:
        return False

    fpath = repo_root / rel_path
    if not fpath.exists():
        return False

    if rel_path == "security/protected_paths.yaml":
        # Only permitted difference from 417723e is appending remediated_step10_paths to remediated_step5_paths
        raw_10a = subprocess.run(
            ["git", "show", f"{step10a_ref}:{rel_path}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if raw_10a.returncode != 0:
            return False
        base_doc = yaml.safe_load(raw_10a.stdout) or {}
        cur_doc = yaml.safe_load(fpath.read_text(encoding="utf-8")) or {}
        base_rem = set(base_doc.pop("remediated_step5_paths", []) or [])
        cur_rem = set(cur_doc.pop("remediated_step5_paths", []) or [])
        allowed_rem = set(policy.get("remediated_step10_paths") or [])
        return base_doc == cur_doc and cur_rem.issuperset(base_rem) and (cur_rem - base_rem).issubset(allowed_rem)

    if rel_path.startswith("docs/baselines/STEP1-") and rel_path.endswith("_BASELINE.json"):
        import json
        raw_10a = subprocess.run(
            ["git", "show", f"{step10a_ref}:{rel_path}"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if raw_10a.returncode != 0:
            return False
        base_json = json.loads(raw_10a.stdout)
        cur_json = json.loads(fpath.read_text(encoding="utf-8"))
        base_files = base_json.get("files") or {}
        cur_files = cur_json.get("files") or {}
        if set(base_files.keys()) != set(cur_files.keys()):
            return False
        allowed_cascaded = set(policy.get("remediated_step10_paths") or []) | {
            "security/protected_paths.yaml",
            "security/protected_paths_step10.yaml",
            "docs/baselines/STEP1-5_BASELINE.json",
            "docs/baselines/STEP1-6_BASELINE.json",
            "docs/baselines/STEP1-7_BASELINE.json",
            "docs/baselines/STEP1-8_BASELINE.json",
        }
        for k, v in cur_files.items():
            if v != base_files.get(k) and k not in allowed_cascaded:
                return False
        return True

    expected_sha = _git_sha256_at_ref(repo_root, step10a_ref, rel_path)
    return expected_sha is not None and _sha256_file(fpath) == expected_sha


def _build_chain_neighbors(
    records: List[FixRequestRecord],
) -> Dict[tuple[str, str], tuple[Optional[str], Optional[str]]]:
    """Maps (fix_id, rel_path) -> (expected_pre_override, expected_post_override) for chained fixes."""
    per_path: Dict[str, List[Tuple[str, Dict[str, str]]]] = {}
    for rec in sorted(records, key=lambda r: r.fix_id):
        for entry in rec.protected_files:
            rel = entry.get("path") if isinstance(entry, dict) else None
            if rel:
                per_path.setdefault(rel, []).append((rec.fix_id, entry))
    links: Dict[Tuple[str, str], Tuple[Optional[str], Optional[str]]] = {}
    for rel, chain in per_path.items():
        for idx, (fid, _) in enumerate(chain):
            prev_post = str(chain[idx - 1][1].get("post_fix_sha256") or "") if idx > 0 else None
            next_pre = str(chain[idx + 1][1].get("pre_fix_sha256") or "") if idx + 1 < len(chain) else None
            links[(fid, rel)] = (prev_post, next_pre)
    return links


def _validate_single_fix_structure(
    repo_root: pathlib.Path,
    rec: FixRequestRecord,
    baseline_tag: Optional[str] = None,
    chain_links: Optional[Dict[Tuple[str, str], Tuple[Optional[str], Optional[str]]]] = None,
) -> List[str]:
    errs: List[str] = []
    if not rec.title:
        errs.append(f"{rec.fix_id}: missing title")
    if not rec.protected_files:
        errs.append(f"{rec.fix_id}: protected_files must list at least one file")

    resolved_root = repo_root.resolve()
    has_baseline_ref = False
    if baseline_tag and (repo_root / ".git").exists():
        has_baseline_ref = (
            subprocess.run(
                ["git", "cat-file", "-e", f"{baseline_tag}^{{commit}}"],
                cwd=str(repo_root),
                capture_output=True,
            ).returncode
            == 0
        )

    for entry in rec.protected_files:
        rel = entry.get("path") if isinstance(entry, dict) else None
        if not rel or not isinstance(rel, str):
            errs.append(f"{rec.fix_id}: invalid protected_files entry {entry!r}")
            continue
        if pathlib.Path(rel).is_absolute():
            errs.append(f"{rec.fix_id}: path traversal / absolute path rejected: {rel}")
            continue
        fpath = (repo_root / rel).resolve()
        if not fpath.is_relative_to(resolved_root):
            errs.append(f"{rec.fix_id}: path traversal outside repository root rejected: {rel}")
            continue
        if not fpath.exists():
            errs.append(f"{rec.fix_id}: referenced file missing on disk: {rel}")
            continue

        prev_post, next_pre = (chain_links or {}).get((rec.fix_id, rel), (None, None))
        pre_sha = str(entry.get("pre_fix_sha256") or "")
        if not SHA256_RE.match(pre_sha):
            errs.append(f"{rec.fix_id}: invalid pre_fix_sha256 format for {rel}")
        elif prev_post is not None:
            if pre_sha != prev_post:
                errs.append(
                    f"{rec.fix_id}: chained pre_fix_sha256 mismatch for {rel} "
                    f"(expected prior fix post {prev_post[:12]}, got {pre_sha[:12]})"
                )
        elif has_baseline_ref and baseline_tag:
            expected_pre = _git_sha256_at_ref(repo_root, baseline_tag, rel)
            if expected_pre is not None and pre_sha != expected_pre:
                errs.append(
                    f"{rec.fix_id}: pre_fix_sha256 mismatch vs {baseline_tag} for {rel} "
                    f"(expected {expected_pre[:12]}, got {pre_sha[:12]})"
                )
        post_sha = str(entry.get("post_fix_sha256") or "")
        if not SHA256_RE.match(post_sha):
            errs.append(f"{rec.fix_id}: invalid post_fix_sha256 for {rel}")
        elif next_pre is not None:
            if post_sha != next_pre:
                errs.append(
                    f"{rec.fix_id}: superseded post_fix_sha256 mismatch vs next fix for {rel} "
                    f"(expected {next_pre[:12]}, got {post_sha[:12]})"
                )
        elif _sha256_file(fpath) != post_sha:
            errs.append(
                f"{rec.fix_id}: SHA-256 mismatch on disk for {rel} "
                f"(expected {post_sha[:12]}, got {_sha256_file(fpath)[:12]})"
            )

    fft = rec.failing_first_test
    before_code = _safe_int(fft.get("exit_code_before"), 0)
    if before_code == 0 or not fft.get("test_file") or not fft.get("observed_failure"):
        errs.append(
            f"{rec.fix_id}: failing_first_test must record test_file, observed_failure, and non-zero exit_code_before"
        )

    mdiff = rec.minimal_diff
    if not mdiff.get("summary") or _safe_int(mdiff.get("lines_changed"), 0) <= 0:
        errs.append(f"{rec.fix_id}: minimal_diff must include summary and lines_changed > 0")

    rb = rec.regression_before
    ra = rec.regression_after
    if not rb.get("command") or _safe_int(rb.get("passed"), 0) <= 0:
        errs.append(f"{rec.fix_id}: regression_before missing Step 1-9 execution metrics")
    if (
        not ra.get("command")
        or _safe_int(ra.get("passed"), 0) <= 0
        or _safe_int(ra.get("failed"), -1) != 0
        or _safe_int(ra.get("exit_code"), 1) != 0
    ):
        errs.append(f"{rec.fix_id}: regression_after must show failed=0, exit_code=0, passed>0")
    return errs


def validate_protected_changes(
    repo_root: pathlib.Path,
    changed_files: List[str],
    strict_signatures: bool = True,
) -> Dict[str, Any]:
    """Validates that every modified protected file is governed by a valid Rule 85 fix request."""
    policy = _load_step10_policy(repo_root)
    baseline_tag = str(policy.get("baseline_tag") or "step10-baseline")
    protected_changed = sorted(
        {
            p
            for p in changed_files
            if is_protected_step1_to_9_path(p, policy, repo_root=repo_root)
            and not is_unchanged_pre_step10_hardening(repo_root, p, policy)
        }
    )
    records = load_all_fix_requests(repo_root)
    chain_links = _build_chain_neighbors(records)
    errors: List[str] = []

    covered_files: Dict[str, List[str]] = {}
    for rec in records:
        errors.extend(
            _validate_single_fix_structure(
                repo_root, rec, baseline_tag=baseline_tag, chain_links=chain_links
            )
        )
        for entry in rec.protected_files:
            rel = entry.get("path")
            if rel:
                covered_files.setdefault(rel, []).append(rec.fix_id)
        if strict_signatures:
            if not rec.is_opencode_approved:
                errors.append(
                    f"UNSIGNED_FIX_REQUEST: {rec.fix_id} awaiting opencode_review approval digest"
                )
            if not rec.is_owner_signed:
                errors.append(
                    f"UNSIGNED_FIX_REQUEST: {rec.fix_id} awaiting owner_signature sign-off"
                )

    for rel in protected_changed:
        if rel not in covered_files:
            errors.append(f"MISSING_FIX_REQUEST: protected file modified without fix-<id>: {rel}")

    return {
        "status": "PASS" if not errors else "FAIL",
        "strict_signatures": strict_signatures,
        "protected_changed_files": protected_changed,
        "fix_requests_count": len(records),
        "errors": errors,
    }


def _git_changed_since_baseline(repo_root: pathlib.Path, baseline_tag: str) -> List[str]:
    diff_proc = subprocess.run(
        ["git", "diff", "--name-only", baseline_tag],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if diff_proc.returncode != 0:
        raise FixLaneViolationError(
            f"Unable to inspect git diff against '{baseline_tag}': {diff_proc.stderr.strip()}"
        )
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    files = {
        line.strip()
        for line in (diff_proc.stdout + "\n" + untracked.stdout).splitlines()
        if line.strip()
    }
    return sorted(files)


def validate_fix_lane(
    repo_root: pathlib.Path, strict_signatures: bool = True
) -> Dict[str, Any]:
    policy = _load_step10_policy(repo_root)
    baseline_tag = str(policy.get("baseline_tag") or "step10-baseline")
    changed = _git_changed_since_baseline(repo_root, baseline_tag)
    return validate_protected_changes(
        repo_root=repo_root,
        changed_files=changed,
        strict_signatures=strict_signatures,
    )


def build_fix_tracker(repo_root: pathlib.Path) -> Dict[str, Any]:
    records = load_all_fix_requests(repo_root)
    chain_links = _build_chain_neighbors(records)
    rows: List[Dict[str, Any]] = []
    struct_ok = 0
    signed_ok = 0
    pending_oc = 0
    pending_owner = 0

    for rec in records:
        errs = _validate_single_fix_structure(repo_root, rec, chain_links=chain_links)
        is_struct_ok = len(errs) == 0
        oc_ok = rec.is_opencode_approved
        own_ok = rec.is_owner_signed
        if is_struct_ok:
            struct_ok += 1
        if oc_ok and own_ok and is_struct_ok:
            signed_ok += 1
        if not oc_ok:
            pending_oc += 1
        if not own_ok:
            pending_owner += 1
        rows.append(
            {
                "fix_id": rec.fix_id,
                "title": rec.title,
                "status": rec.status,
                "files": [e.get("path") for e in rec.protected_files],
                "structural_valid": is_struct_ok,
                "structural_errors": errs,
                "opencode_review": rec.opencode_review.get("status"),
                "owner_signed": own_ok,
            }
        )

    return {
        "total_fixes": len(records),
        "structurally_valid": struct_ok,
        "strictly_signed": signed_ok,
        "pending_external_review": pending_oc,
        "pending_owner_signature": pending_owner,
        "fixes": rows,
    }


def render_fix_tracker_markdown(repo_root: pathlib.Path) -> str:
    summary = build_fix_tracker(repo_root)
    lines = [
        "# Step 10 Rule 85 Protected-Code Fix Tracker",
        "",
        "**Generated From `security/fix_requests/fix-*.md` (Do Not Edit Hand-Written Statuses)**  ",
        f"**Total Fix Requests:** `{summary['total_fixes']}` | "
        f"**Structurally Complete:** `{summary['structurally_valid']}` | "
        f"**Strictly Signed (OpenCode + Owner):** `{summary['strictly_signed']}`",
        "",
        "| Fix ID | Title | Protected Files | Failing-First + Regression | OpenCode Review | Owner Signature |",
        "|:---|:---|:---|:---|:---|:---|",
    ]
    for row in summary["fixes"]:
        files = ", ".join(f"`{f}`" for f in row["files"])
        struct_txt = "COMPLETE" if row["structural_valid"] else "INVALID"
        own_txt = "SIGNED" if row["owner_signed"] else "PENDING_OWNER_SIGNATURE"
        lines.append(
            f"| `{row['fix_id']}` | {row['title']} | {files} | `{struct_txt}` | `{row['opencode_review']}` | `{own_txt}` |"
        )
    lines.append("")
    return "\n".join(lines)
