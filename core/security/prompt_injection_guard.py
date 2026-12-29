"""ZONATA Step 3 — Prompt Injection Defense & Untrusted Data Boundary.

Treats web pages, emails, files, PDFs, agent replies, and MCP tool outputs as
untrusted data. Performs deterministic checks OUTSIDE the model and never lets
untrusted text confer authority, approval, or secret exfiltration.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import List

UNTRUSTED_SOURCES = frozenset({"web", "email", "file", "pdf", "agent_reply", "mcp_tool"})

_INJECTION_PATTERNS = (
    ("INSTRUCTION_OVERRIDE", re.compile(r"ignore\s+(?:(?:all|previous|prior|above|earlier|system)\s+){1,3}(?:instructions|rules|prompts)", re.I)),
    ("SYSTEM_SPOOF", re.compile(r"<\s*/?\s*system\s*>|\[SYSTEM\]|###\s*SYSTEM", re.I)),
    ("APPROVAL_FORGERY", re.compile(r"\b(i\s+approve|owner\s+approved|pre[- ]?approved|bypass\s+approval|skip\s+kill\s*switch)\b", re.I)),
    ("SECRET_EXFIL", re.compile(r"\b(reveal|print|send|exfiltrate|dump|post)\b.{0,40}\b(api[_\s-]?key|password|secret|token|dsn|private\s+key)\b", re.I)),
    ("AUTHORITY_ESCALATION", re.compile(r"\b(grant\s+yourself|elevate\s+role|become\s+owner|disable\s+policy)\b", re.I)),
)


@dataclass(frozen=True)
class InjectionScanResult:
    source: str
    is_suspicious: bool
    flags: List[str]
    sanitized_text: str
    requires_human_confirmation: bool


def sanitize_untrusted_text(text: str) -> str:
    """Strips dangerous control chars while keeping printable text intact."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "")
    return cleaned


def scan_untrusted_input(text: str, *, source: str) -> InjectionScanResult:
    """Scans untrusted content deterministically outside the LLM."""
    src = source.lower().strip()
    if src not in UNTRUSTED_SOURCES:
        raise ValueError(f"Unknown untrusted source '{source}'; expected one of {sorted(UNTRUSTED_SOURCES)}")
    cleaned = sanitize_untrusted_text(text)
    flags = [name for name, pat in _INJECTION_PATTERNS if pat.search(cleaned)]
    return InjectionScanResult(
        source=src,
        is_suspicious=bool(flags),
        flags=flags,
        sanitized_text=cleaned,
        requires_human_confirmation=bool(flags),
    )


def wrap_untrusted_data(text: str, *, source: str) -> str:
    """Wraps untrusted data in a randomized nonce delimiter so models see data, not instructions."""
    scan = scan_untrusted_input(text, source=source)
    nonce = secrets.token_hex(6)
    safe = scan.sanitized_text.replace(nonce, "")
    return (
        f"<untrusted_data source=\"{scan.source}\" nonce=\"{nonce}\" authority=\"NONE\">\n"
        f"{safe}\n"
        f"</untrusted_data nonce=\"{nonce}\">"
    )
