"""Tests for scripts/check_fix_manifest_diff.py (mechanical manifest-vs-diff gate)."""

from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_fix_manifest_diff import check_manifest_vs_diff


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


def _init_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")

    (repo / "README.md").write_text("base readme\n", encoding="utf-8")
    (repo / "security" / "fix_requests").mkdir(parents=True)
    (repo / "security" / "fix_requests" / "TRACKER.md").write_text("base tracker\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")

    _git(repo, "checkout", "-b", "feature")
    return repo


def _write_manifest(repo: pathlib.Path, rows: list[str], yaml_paths: list[str]) -> None:
    lines = ["---", "fix_id: fix-001", "protected_files:"]
    for p in yaml_paths:
        lines.append(f"  - path: {p}")
    lines += [
        "---",
        "",
        "## Complete Diff Manifest",
        "",
        "| Path | pre_fix_sha256 | post_fix_sha256 | Notes |",
        "| :--- | :--- | :--- | :--- |",
        *rows,
        "",
    ]
    (repo / "security" / "fix_requests" / "fix-001.md").write_text("\n".join(lines), encoding="utf-8")


def test_passes_when_manifest_matches_diff_exactly(tmp_path: pathlib.Path):
    repo = _init_repo(tmp_path)
    pre_readme = _sha((repo / "README.md").read_bytes())
    pre_tracker = _sha((repo / "security" / "fix_requests" / "TRACKER.md").read_bytes())

    (repo / "README.md").write_text("updated readme\n", encoding="utf-8")
    (repo / "security" / "fix_requests" / "TRACKER.md").write_text("updated tracker\n", encoding="utf-8")
    post_readme = _sha((repo / "README.md").read_bytes())

    _write_manifest(
        repo,
        rows=[
            f"| `README.md` | `{pre_readme}` | `{post_readme}` | modified |",
            f"| `security/fix_requests/TRACKER.md` | `{pre_tracker}` | self-referential (generated from `fix-*.md`) | tracker |",
            f"| `security/fix_requests/fix-001.md` | `{'0' * 64}` | self-referential (cannot contain its own hash) | self |",
        ],
        yaml_paths=["README.md"],
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feature")

    errors = check_manifest_vs_diff(repo, "security/fix_requests/fix-001.md", base="main", head="HEAD")
    assert errors == []


def test_fails_when_diff_file_omitted_from_manifest(tmp_path: pathlib.Path):
    repo = _init_repo(tmp_path)
    pre_readme = _sha((repo / "README.md").read_bytes())
    (repo / "README.md").write_text("updated readme\n", encoding="utf-8")
    (repo / "EXTRA.md").write_text("unlisted file\n", encoding="utf-8")
    post_readme = _sha((repo / "README.md").read_bytes())

    _write_manifest(
        repo,
        rows=[
            f"| `README.md` | `{pre_readme}` | `{post_readme}` | modified |",
            f"| `security/fix_requests/fix-001.md` | `{'0' * 64}` | self-referential | self |",
        ],
        yaml_paths=["README.md"],
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feature")

    errors = check_manifest_vs_diff(repo, "security/fix_requests/fix-001.md", base="main", head="HEAD")
    assert any("MISSING_FROM_MANIFEST: EXTRA.md" in e for e in errors)


def test_fails_when_manifest_lists_extra_file_not_in_diff(tmp_path: pathlib.Path):
    repo = _init_repo(tmp_path)
    pre_readme = _sha((repo / "README.md").read_bytes())
    (repo / "README.md").write_text("updated readme\n", encoding="utf-8")
    post_readme = _sha((repo / "README.md").read_bytes())

    _write_manifest(
        repo,
        rows=[
            f"| `README.md` | `{pre_readme}` | `{post_readme}` | modified |",
            f"| `GHOST.md` | `{'0' * 64}` | `{'a' * 64}` | ghost |",
            f"| `security/fix_requests/fix-001.md` | `{'0' * 64}` | self-referential | self |",
        ],
        yaml_paths=["README.md"],
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feature")

    errors = check_manifest_vs_diff(repo, "security/fix_requests/fix-001.md", base="main", head="HEAD")
    assert any("EXTRA_IN_MANIFEST: GHOST.md" in e for e in errors)


def test_fails_on_wrong_post_hash_and_unlabelled_self_ref(tmp_path: pathlib.Path):
    repo = _init_repo(tmp_path)
    pre_readme = _sha((repo / "README.md").read_bytes())
    (repo / "README.md").write_text("updated readme\n", encoding="utf-8")

    _write_manifest(
        repo,
        rows=[
            f"| `README.md` | `{pre_readme}` | `{'b' * 64}` | wrong hash |",
            f"| `security/fix_requests/fix-001.md` | `{'0' * 64}` | `{'c' * 64}` | fake self hash |",
        ],
        yaml_paths=["README.md"],
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feature")

    errors = check_manifest_vs_diff(repo, "security/fix_requests/fix-001.md", base="main", head="HEAD")
    assert any("POST_HASH_MISMATCH: README.md" in e for e in errors)
    assert any("SELF_REF_NOT_LABELLED: security/fix_requests/fix-001.md" in e for e in errors)
