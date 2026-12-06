"""AI CEO research briefs with mandatory citations.

The CEO may summarise the web, but every finding must point at a source that was
actually read, with a quote. Uncited findings are refused instead of being
smoothed over. Sources carry a data class so free-model output is never presented
as live research.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List

LIVE_WEB = "LIVE_WEB"
SYNTHETIC = "SYNTHETIC_TEST"


class ResearchError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _clean_sources(sources: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    cleaned: Dict[str, Dict[str, Any]] = {}
    for source in sources or []:
        sid = str(source.get("source_id") or "").strip()
        if not sid:
            raise ResearchError("SOURCE_ID_REQUIRED", "Every source needs a source_id")
        if sid in cleaned:
            raise ResearchError("DUPLICATE_SOURCE", f"Duplicate source_id {sid}")
        title = str(source.get("title") or "").strip()
        url = str(source.get("url") or "").strip()
        publisher = str(source.get("publisher") or "").strip()
        checked_on = str(source.get("checked_on") or "").strip()
        data_class = str(source.get("data_class") or SYNTHETIC).strip().upper()
        if data_class == LIVE_WEB and not url:
            raise ResearchError("SOURCE_URL_REQUIRED", f"Live source {sid} needs a url")
        if not (title and publisher and checked_on):
            raise ResearchError("SOURCE_INCOMPLETE", f"Source {sid} needs title, publisher and checked_on")
        cleaned[sid] = {
            "source_id": sid,
            "title": title,
            "url": url,
            "publisher": publisher,
            "checked_on": checked_on,
            "data_class": data_class,
        }
    return cleaned


def _clean_finding(finding: Dict[str, Any], sources: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    text = str(finding.get("finding") or "").strip()
    if not text:
        raise ResearchError("FINDING_TEXT_REQUIRED", "A finding needs text")
    evidence: List[Dict[str, str]] = []
    for item in finding.get("evidence") or []:
        sid = str(item.get("source_id") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if sid not in sources:
            raise ResearchError("UNKNOWN_SOURCE", f"Finding cites unknown source {sid}")
        if not quote:
            raise ResearchError("QUOTE_REQUIRED", f"Finding must quote source {sid}")
        evidence.append({"source_id": sid, "quote": quote})
    if not evidence:
        raise ResearchError("UNCITED_FINDING", f"Finding has no source: {text[:60]}")
    return {"finding": text, "evidence": evidence}


def build_research_brief(
    question: str,
    sources: Iterable[Dict[str, Any]],
    findings: Iterable[Dict[str, Any]],
    as_of: float | None = None,
) -> Dict[str, Any]:
    question = str(question or "").strip()
    if not question:
        raise ResearchError("QUESTION_REQUIRED", "Research needs a question")
    sources_by_id = _clean_sources(sources)
    cleaned_findings = [_clean_finding(f, sources_by_id) for f in (findings or [])]

    cited = {item["source_id"] for f in cleaned_findings for item in f["evidence"]}
    distinct = len(cited)
    if distinct >= 2:
        confidence = "HIGH"
    elif distinct == 1:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    classes = {s["data_class"] for s in sources_by_id.values()}
    data_class = LIVE_WEB if classes and classes == {LIVE_WEB} else SYNTHETIC

    return {
        "question": question,
        "as_of": as_of if as_of is not None else time.time(),
        "sources": list(sources_by_id.values()),
        "findings": cleaned_findings,
        "cited_sources": sorted(cited),
        "confidence": confidence,
        "data_class": data_class,
        "disclosure": (
            "Live sources read and cited."
            if data_class == LIVE_WEB
            else "Synthetic/test sources only; not live web research."
        ),
    }
