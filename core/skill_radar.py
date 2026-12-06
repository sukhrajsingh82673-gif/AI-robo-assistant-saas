"""Skill radar.

Before a skill is adopted it must have a known licence and an honest source.
The radar ranks candidates and refuses anything it cannot license-check; it never
silently installs code.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List

ALLOWED_LICENCES = {"MIT", "APACHE-2.0", "BSD-3-CLAUSE", "BSD-2-CLAUSE", "ISC", "MPL-2.0"}
REVIEW_LICENCES = {"GPL-3.0", "AGPL-3.0", "LGPL-3.0", "UNLICENSED"}


class SkillRadarError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def evaluate(candidate: Dict[str, Any]) -> Dict[str, Any]:
    name = str(candidate.get("name") or "").strip()
    if not name:
        raise SkillRadarError("SKILL_NAME_REQUIRED", "A candidate needs a name")
    licence = str(candidate.get("licence") or "").strip().upper()
    source = str(candidate.get("source_url") or "").strip()
    if not licence:
        raise SkillRadarError("LICENCE_REQUIRED", f"{name} has no licence")
    if licence not in ALLOWED_LICENCES and licence not in REVIEW_LICENCES:
        raise SkillRadarError("LICENCE_UNKNOWN", f"{name} licence {licence} is not recognised")
    if not source:
        raise SkillRadarError("SOURCE_REQUIRED", f"{name} needs a source_url")

    if licence in REVIEW_LICENCES:
        decision = "REVIEW"
        reason = f"{licence} needs a human licence review"
    else:
        decision = "ADOPT"
        reason = f"{licence} is allowed"

    return {
        "name": name,
        "version": str(candidate.get("version") or "0.0.0"),
        "licence": licence,
        "source_url": source,
        "decision": decision,
        "reason": reason,
        "checked_at": time.time(),
    }


def scan(candidates: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    items = list(candidates or [])
    counts: Dict[tuple, int] = {}
    for candidate in items:
        key = (
            str(candidate.get("name") or "").strip().lower(),
            str(candidate.get("version") or "0.0.0"),
        )
        counts[key] = counts.get(key, 0) + 1

    results: List[Dict[str, Any]] = []
    for candidate in items:
        result = evaluate(candidate)
        key = (result["name"].lower(), result["version"])
        if counts.get(key, 0) > 1:
            result["decision"] = "REVIEW"
            result["reason"] = "Duplicate name and version in this scan"
        results.append(result)
    order = {"ADOPT": 0, "REVIEW": 1}
    results.sort(key=lambda r: (order.get(r["decision"], 2), r["name"].lower()))
    return {"candidates": results, "adopt": sum(1 for r in results if r["decision"] == "ADOPT")}


def adopt(result: Dict[str, Any], owner_approved: bool) -> Dict[str, Any]:
    if result.get("decision") != "ADOPT":
        raise SkillRadarError("NOT_ADOPTABLE", "Only ADOPT candidates can be installed")
    if not owner_approved:
        raise SkillRadarError("OWNER_APPROVAL_REQUIRED", "Owner approval is required to install a skill")
    return {
        "name": result["name"],
        "version": result["version"],
        "licence": result["licence"],
        "source_url": result["source_url"],
        "status": "ADOPTED",
        "adopted_at": time.time(),
    }
