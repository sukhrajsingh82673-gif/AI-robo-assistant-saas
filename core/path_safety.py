"""Unified tenant-safe path joining & key validation helpers.

Every filesystem and object-storage key resolution passes through this module
so path traversal (``..``), absolute paths (``/``), backslashes, null bytes,
and symlink escapes out of the tenant root are uniformly rejected.
"""

from __future__ import annotations

import os
import pathlib
from typing import Iterable, Tuple, Union


class PathSafetyError(ValueError):
    """Raised when a path or storage key violates tenant containment."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _split_clean_parts(parts: Iterable[str]) -> Tuple[str, ...]:
    cleaned = []
    for raw in parts:
        if raw is None:
            raise PathSafetyError("INVALID_PATH_COMPONENT", "Path component cannot be None")
        s = str(raw)
        if not s or "\x00" in s:
            raise PathSafetyError("INVALID_PATH_COMPONENT", "Path component cannot be empty or contain null bytes")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in s):
            raise PathSafetyError("INVALID_PATH_COMPONENT", "Path component cannot contain control characters")
        if s.startswith("/") or s.startswith("\\"):
            raise PathSafetyError("ABSOLUTE_PATH_FORBIDDEN", f"Absolute path component rejected: {s!r}")
        if "\\" in s:
            raise PathSafetyError("PATH_TRAVERSAL", f"Backslash not allowed in path component: {s!r}")
        # Reject Windows-style drive letters such as C:\ or D:foo
        if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
            raise PathSafetyError("ABSOLUTE_PATH_FORBIDDEN", f"Drive-qualified path rejected: {s!r}")
        segs = s.split("/")
        for seg in segs:
            if not seg or seg in (".", ".."):
                raise PathSafetyError("PATH_TRAVERSAL", f"Invalid or traversal segment {seg!r} in {s!r}")
            cleaned.append(seg)
    return tuple(cleaned)


def validate_single_segment(name: str, label: str = "segment") -> str:
    """Validate a single folder/file name with zero path separators or traversal."""
    if name is None:
        raise PathSafetyError("INVALID_PATH_COMPONENT", f"{label} cannot be None")
    s = str(name).strip()
    if not s or "\x00" in s:
        raise PathSafetyError("INVALID_PATH_COMPONENT", f"{label} cannot be empty")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in s):
        raise PathSafetyError("INVALID_PATH_COMPONENT", f"{label} cannot contain control characters")
    if s.startswith("/") or s.startswith("\\") or "/" in s or "\\" in s:
        if s.startswith("/"):
            raise PathSafetyError("ABSOLUTE_PATH_FORBIDDEN", f"Absolute path rejected in {label}: {s!r}")
        raise PathSafetyError("PATH_TRAVERSAL", f"Path separator rejected in {label}: {s!r}")
    if s in (".", "..") or ".." in s.split("/"):
        raise PathSafetyError("PATH_TRAVERSAL", f"Traversal rejected in {label}: {s!r}")
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        raise PathSafetyError("ABSOLUTE_PATH_FORBIDDEN", f"Drive prefix rejected in {label}: {s!r}")
    return s


def validate_relative_key(*parts: str) -> str:
    """Return a clean slash-joined key confined under the caller's tenant prefix."""
    cleaned = _split_clean_parts(parts)
    if not cleaned:
        raise PathSafetyError("INVALID_PATH_COMPONENT", "Empty storage key")
    return "/".join(cleaned)


def _check_no_symlinks(start: pathlib.Path, end: pathlib.Path) -> None:
    """Ensure neither ``start`` nor any descendant up to ``end`` is a symlink."""
    # Check existing ancestors along the relative chain
    cur = start
    # codeql[py/path-injection] Inputs are validated by validate_single_segment/_split_clean_parts.
    if cur.is_symlink():
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in storage path: {cur}")
    rel = end.relative_to(start)
    for part in rel.parts:
        cur = cur / part
        # codeql[py/path-injection] rel is derived from validated, contained path components.
        if cur.is_symlink():
            raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in storage path: {cur}")


def safe_tenant_join(
    base_dir: Union[str, os.PathLike[str]],
    tenant_id: str,
    *parts: str,
) -> pathlib.Path:
    """Resolve ``<base_dir>/<tenant_id>/<parts...>`` inside the tenant directory.

    Rejects empty components, ``..``, leading ``/``, backslashes, drive
    letters, symlinks at any prefix/target, and any resolved target outside the
    tenant root.
    """
    safe_tenant = validate_single_segment(tenant_id, label="tenant_id")
    base_path = pathlib.Path(base_dir)
    if base_path.is_symlink():
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Base storage path cannot be a symlink: {base_path}")
    resolved_base = base_path.resolve(strict=False)
    tenant_root_unres = resolved_base / safe_tenant
    if tenant_root_unres.is_symlink():
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Tenant directory cannot be a symlink: {tenant_root_unres}")
    tenant_root = tenant_root_unres.resolve(strict=False)

    cleaned = _split_clean_parts(parts)
    if not cleaned:
        raise PathSafetyError("INVALID_PATH_COMPONENT", "Target path under tenant directory is required")

    target_unres = tenant_root_unres
    for seg in cleaned:
        target_unres = target_unres / seg

    _check_no_symlinks(resolved_base, target_unres)
    resolved_target = target_unres.resolve(strict=False)
    try:
        inside = resolved_target.is_relative_to(tenant_root)
    except AttributeError:  # pragma: no cover (Python <3.9 fallback)
        inside = str(resolved_target).startswith(str(tenant_root) + os.sep)
    if not inside or resolved_target == tenant_root:
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Resolved path escapes tenant root: {resolved_target}")
    return resolved_target


def assert_safe_existing_file(
    base_dir: Union[str, os.PathLike[str]],
    file_path: Union[str, os.PathLike[str]],
    tenant_id: Optional[str] = None,
) -> pathlib.Path:
    """Validate an existing target path strictly via unresolved prefix symlink checks + containment."""
    base_p = pathlib.Path(base_dir)
    # codeql[py/path-injection] base_dir is the trusted storage root, not request data.
    if base_p.is_symlink():
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in base path: {base_p}")
    # codeql[py/path-injection] base_dir is the trusted storage root, not request data.
    resolved_base = base_p.resolve(strict=False)
    expected_root = (
        (resolved_base / validate_single_segment(tenant_id, label="tenant_id")).resolve(strict=False)
        if tenant_id
        else resolved_base
    )

    raw_p = pathlib.Path(file_path)
    if raw_p.is_symlink():
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in target path: {raw_p}")

    # Normalize lexical '..' WITHOUT resolving symlinks when checking component chain under base_dir
    abs_unres = pathlib.Path(os.path.abspath(str(raw_p)))
    try:
        rel_from_base = abs_unres.relative_to(resolved_base)
    except ValueError:
        try:
            abs_base = pathlib.Path(os.path.abspath(str(base_dir)))
            rel_from_base = abs_unres.relative_to(abs_base)
            cur_chk = abs_base
        except ValueError as exc:
            raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Target path escapes base root: {file_path}") from exc
    else:
        cur_chk = resolved_base

    for part in rel_from_base.parts:
        cur_chk = cur_chk / part
        # codeql[py/path-injection] The chain is normalized and confined under base_dir above.
        if cur_chk.is_symlink():
            raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in path chain: {cur_chk}")

    resolved_target = abs_unres.resolve(strict=False)
    if not resolved_target.is_relative_to(expected_root):
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Resolved path escapes tenant root: {resolved_target}")
    _check_no_symlinks(resolved_base, resolved_target)
    return resolved_target
