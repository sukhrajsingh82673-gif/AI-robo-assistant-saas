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
    base_unres = os.path.abspath(str(base_dir))
    tenant_root_unres = os.path.join(base_unres, safe_tenant)

    cleaned = _split_clean_parts(parts)
    if not cleaned:
        raise PathSafetyError("INVALID_PATH_COMPONENT", "Target path under tenant directory is required")

    target_unres = os.path.abspath(os.path.join(tenant_root_unres, *cleaned))
    if target_unres != tenant_root_unres and not target_unres.startswith(tenant_root_unres + os.sep):
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Resolved path escapes tenant root: {target_unres}")

    target_real = os.path.realpath(target_unres)
    if target_real != tenant_root_unres and not target_real.startswith(tenant_root_unres + os.sep):
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Resolved path escapes tenant root: {target_real}")
    if target_real == tenant_root_unres:
        raise PathSafetyError("INVALID_PATH_COMPONENT", "Target path under tenant directory is required")
    if target_real != target_unres:
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in storage path: {target_unres}")
    return pathlib.Path(target_real)


def assert_safe_existing_file(
    base_dir: Union[str, os.PathLike[str]],
    file_path: Union[str, os.PathLike[str]],
    tenant_id: Optional[str] = None,
) -> pathlib.Path:
    """Validate an existing target path strictly via unresolved prefix checks + containment."""
    base_unres = os.path.abspath(str(base_dir))
    expected_root = base_unres
    if tenant_id:
        expected_root = os.path.join(base_unres, validate_single_segment(tenant_id, label="tenant_id"))
    expected_root = os.path.abspath(expected_root)

    raw_abs = os.path.abspath(str(file_path))
    if raw_abs != expected_root and not raw_abs.startswith(expected_root + os.sep):
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Target path escapes base root: {file_path}")
    if raw_abs == expected_root:
        raise PathSafetyError("INVALID_PATH_COMPONENT", "Target path must name a file under the root")

    target_real = os.path.realpath(raw_abs)
    if not target_real.startswith(expected_root + os.sep):
        raise PathSafetyError("OUTSIDE_TENANT_ROOT", f"Resolved path escapes tenant root: {target_real}")
    if target_real != raw_abs:
        raise PathSafetyError("SYMLINK_FORBIDDEN", f"Symlink disallowed in target path: {raw_abs}")
    return pathlib.Path(target_real)
