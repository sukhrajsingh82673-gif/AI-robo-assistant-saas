"""
ZONATA Agent Factory — Open-Source Licence Gate (Rule 5).

Audits imported agent/skill packages against approved permissive open-source licences:
Permitted: MIT, Apache 2.0, BSD-2/3-Clause, ISC, CC0, Unlicense.
Forbidden: GPL, AGPL, SSPL, BSL, Elastic, Sustainable-Use (Copyleft / Source-Available).
"""

from __future__ import annotations

import os
import re
from typing import Optional, Set

from core.agent_import.types import LicenseViolationError

# Permitted permissive licenses under Rule 5
PERMITTED_LICENSES: Set[str] = {
    "mit",
    "apache-2.0",
    "apache 2.0",
    "apache-2",
    "apache2",
    "bsd-2-clause",
    "bsd-3-clause",
    "bsd",
    "isc",
    "cc0-1.0",
    "cc0",
    "unlicense",
    "0bsd",
}

DISALLOWED_PATTERN = re.compile(
    r"\b(AGPL|SSPL|BSL|ELASTIC|SUSTAINABLE-USE)\b|\b(?<!L)GPL\b",
    re.IGNORECASE,
)


class LicenseGate:
    """
    Validates open-source package licenses against Rule 5 compliance rules.
    """

    @classmethod
    def detect_license_from_dir(cls, folder_path: Optional[str]) -> Optional[str]:
        if not folder_path or not os.path.isdir(folder_path):
            return None
        for fname in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING"):
            fpath = os.path.join(folder_path, fname)
            if os.path.isfile(fpath):
                try:
                    txt = open(fpath, "r", encoding="utf-8", errors="ignore").read(4096)
                except OSError:
                    continue
                if DISALLOWED_PATTERN.search(txt):
                    return txt[:120]
                if "Apache License" in txt and "Version 2.0" in txt:
                    return "Apache-2.0"
                if "MIT License" in txt or ("Permission is hereby granted, free of charge" in txt and "without restriction" in txt):
                    return "MIT"
                if "Redistribution and use in source and binary forms" in txt:
                    return "BSD-3-Clause"
                if "ISC License" in txt:
                    return "ISC"
        return None

    @classmethod
    def verify_license(cls, license_name: str, folder_path: Optional[str] = None) -> bool:
        clean = (license_name or "").strip()
        if (not clean or "LICENSE" in clean.upper() or "SEE LICENSE" in clean.upper()) and folder_path:
            detected = cls.detect_license_from_dir(folder_path)
            if detected:
                clean = detected
        if not clean:
            raise LicenseViolationError("Package lacks an identifiable license.")

        # Check explicit copyleft regex
        if DISALLOWED_PATTERN.search(clean):
            raise LicenseViolationError(
                f"License '{clean}' is a disallowed copyleft or source-available license per Rule 5."
            )

        # Check allow-list
        norm = clean.lower().replace("_", "-")
        if any(norm == p or norm.startswith(p + " ") or f"({p})" in norm for p in PERMITTED_LICENSES):
            return True

        # Unknown license fails closed
        raise LicenseViolationError(
            f"License '{clean}' is not recognized on the Rule 5 permissive allow-list."
        )
