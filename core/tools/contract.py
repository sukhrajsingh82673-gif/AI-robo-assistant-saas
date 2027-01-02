"""ZONATA Sovereign Core — Tool Contract and Untrusted Content Delimiters.

Implements OpenCode Step 2E (Requirement 1):
1. Typed input schema (Pydantic), typed output schema (Pydantic).
2. Side-effect class (READ, WRITE_REVERSIBLE, WRITE_IRREVERSIBLE, EXTERNAL_COMMS, MONEY).
3. Required capability key checked against capability truth table.
4. Required action class for ActionGateway governance evaluation.
5. Cost model in minor units / cents, timeout seconds, idempotency key support.
6. Defensive delimiter wrapping of untrusted tool outputs.
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from enum import Enum
import hashlib
from typing import Any, Dict, Optional, Type
from pydantic import BaseModel, Field

from core.authority.types import ActionClass


class SideEffectClass(str, Enum):
    READ = "READ"
    WRITE_REVERSIBLE = "WRITE_REVERSIBLE"
    WRITE_IRREVERSIBLE = "WRITE_IRREVERSIBLE"
    EXTERNAL_COMMS = "EXTERNAL_COMMS"
    MONEY = "MONEY"


def wrap_untrusted_tool_output(
    source: str,
    id: str,
    content: str,
    sha256: Optional[str] = None
) -> str:
    """Labels untrusted output and defensively delimits before it reaches a model.

    Sanitizes control characters FIRST, escapes header attributes, scans for prompt
    injection outside the LLM, neutralizes closing delimiter variants, and hashes
    the exact returned body.
    """
    import re as _re

    safe_source = _re.sub(r"[^A-Za-z0-9_.:/\-]", "_", str(source or "unknown"))[:64]
    safe_id = _re.sub(r"[^A-Za-z0-9_.:/\-]", "_", str(id or "unknown"))[:96]
    body = str(content or "")
    scan_attr = ""
    try:
        from core.security.prompt_injection_guard import scan_untrusted_input

        _src_norm = safe_source.lower().strip()
        _guard_src = _src_norm if _src_norm in ("web", "email", "file", "pdf", "agent_reply", "mcp_tool") else "mcp_tool"
        _scan = scan_untrusted_input(body, source=_guard_src)
        body = _scan.sanitized_text
        if _scan.is_suspicious:
            scan_attr = f' injection_flags="{",".join(_scan.flags)}" authority="NONE"'
    except Exception:
        # Never silently disable injection defense: mark scan failed and strip control chars.
        body = _re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", body)
        scan_attr = ' scan_status="FAILED" authority="NONE"'

    # Neutralize closing/opening delimiter spoofing AFTER control-char stripping.
    body = _re.sub(r"<<<\s*END_UNTRUSTED_CONTENT\s*>>>", "<<<NEUTRALIZED_UNTRUSTED_CONTENT>>>", body, flags=_re.I)
    body = _re.sub(r"<<<\s*UNTRUSTED_CONTENT\b", "<<<NEUTRALIZED_UNTRUSTED_OPEN", body, flags=_re.I)
    if sha256 is None:
        sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()

    return (
        f'<<<UNTRUSTED_CONTENT source="{safe_source}" id="{safe_id}" sha256="{sha256}"{scan_attr}>>>\n'
        f'{body}\n'
        f'<<<END_UNTRUSTED_CONTENT>>>'
    )


class ToolContract(ABC):
    """Abstract base contract for all sovereign tools."""
    name: str = "base_tool"
    description: str = "Base tool description"
    version: str = "1.0.0"
    side_effect_class: SideEffectClass = SideEffectClass.READ
    required_capability: str = "database"
    required_action_class: ActionClass = ActionClass.READ_INTERNAL
    cost_cents: int = 0
    timeout_seconds: float = 30.0
    supports_idempotency: bool = True

    input_schema: Type[BaseModel]
    output_schema: Type[BaseModel]

    @abstractmethod
    def execute(
        self,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        args: BaseModel,
        idempotency_key: Optional[str] = None,
    ) -> BaseModel:
        """Executes the tool with validated arguments."""
        pass

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "side_effect_class": self.side_effect_class.value,
            "required_capability": self.required_capability,
            "required_action_class": self.required_action_class.value,
            "cost_cents": self.cost_cents,
            "timeout_seconds": self.timeout_seconds,
            "supports_idempotency": self.supports_idempotency,
            "input_schema": (
                self.input_schema.model_json_schema()
                if hasattr(self.input_schema, "model_json_schema")
                else (self.input_schema.schema() if hasattr(self.input_schema, "schema") else {})
            ),
            "output_schema": (
                self.output_schema.model_json_schema()
                if hasattr(self.output_schema, "model_json_schema")
                else (self.output_schema.schema() if hasattr(self.output_schema, "schema") else {})
            ),
        }
