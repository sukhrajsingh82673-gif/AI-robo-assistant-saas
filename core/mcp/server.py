"""ZONATA Sovereign Core — Sandboxed MCP Server.

Implements OpenCode Step 4G (Defensive Wrapping & Protocol Compliance):
Exposes safe internal capabilities over standard MCP JSON-RPC protocol.
Guarantees that all output returned to callers is defensively delimited
using wrap_untrusted_tool_output(...) to neutralize injection payload attempts.
"""

from __future__ import annotations
import json
import time
import logging
from typing import Any, Dict, List, Optional

from core.tools.contract import wrap_untrusted_tool_output
from core.tools.registry import tool_registry

logger = logging.getLogger(__name__)


class SandboxedMCPServer:
    """Sovereign in-process sandboxed MCP server responding to JSON-RPC requests."""

    def __init__(self, server_id: str = "zonata_core_server"):
        self.server_id = server_id

    def handle_request(self, json_rpc_request: Dict[str, Any]) -> Dict[str, Any]:
        """Handles incoming MCP JSON-RPC 2.0 requests."""
        req_id = json_rpc_request.get("id")
        method = json_rpc_request.get("method", "")
        params = json_rpc_request.get("params", {})

        if method == "tools/list":
            return self._handle_tools_list(req_id)
        elif method == "tools/call":
            return self._handle_tools_call(req_id, params)
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method '{method}' not found"},
            }

    def _handle_tools_list(self, req_id: Any) -> Dict[str, Any]:
        """Lists available sandboxed tools with strictly delimited descriptions."""
        tools = tool_registry.list_tools()
        formatted_tools: List[Dict[str, Any]] = []
        for t in tools:
            formatted_tools.append({
                "name": t.get("name"),
                "description": t.get("description"),
                "inputSchema": t.get("input_schema", {}),
            })
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": formatted_tools},
        }

    def _handle_tools_call(self, req_id: Any, params: Dict[str, Any]) -> Dict[str, Any]:
        """Executes a governed tool with mandatory tenant/company/actor identity and safe untrusted wrapping."""
        name = params.get("name", "")
        arguments = params.get("arguments", {})
        tenant_id = str(params.get("tenant_id") or "").strip()
        company_id = str(params.get("company_id") or "").strip()
        actor_id = str(params.get("actor_id") or "").strip()
        if not tenant_id or not company_id or not actor_id:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "tenant_id, company_id, and actor_id are mandatory"},
            }

        tool = tool_registry.get(name)
        if not tool:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Tool '{name}' not found"},
            }

        import uuid
        from pydantic import ValidationError
        from core.action_envelope import ActionEnvelope
        from core.action_gateway import ActionGatewayRejection, action_gateway
        from core.tools.contract import SideEffectClass

        try:
            parsed_args = tool.input_schema(**(arguments if isinstance(arguments, dict) else {}))
        except (ValidationError, Exception) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Invalid arguments for tool '{name}': {exc}"},
            }

        now = time.time()
        cap_id = tool.required_capability if hasattr(tool, "required_capability") and tool.required_capability else "tool_mcp"
        sec = getattr(tool, "side_effect_class", SideEffectClass.READ)
        risk_cls = "HIGH" if sec in (SideEffectClass.MONEY, SideEffectClass.WRITE_IRREVERSIBLE, SideEffectClass.EXTERNAL_COMMS) else "MEDIUM"
        # Single ActionGateway check + single approval/grant consumption; never trust caller principal_type.
        env = ActionEnvelope(
            action_id=f"act_mcp_srv_{name}_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id, company_id=company_id,
            mission_id=str(params.get("mission_id") or f"mcp_srv:{self.server_id}"),
            workflow_id="mcp_server",
            agent_id=actor_id, parent_agent_id=None, capability_id=cap_id,
            target=f"mcp:{self.server_id}:{name}", intent=f"MCP server call {name}",
            parameters_hash="", risk_class=risk_cls,
            authorization_contract_id=params.get("grant_id"),
            approval_id=params.get("approval_id"),
            credential_handle=None,
            idempotency_key=str(params.get("idempotency_key") or ""),
            deadline=now + 30.0, parent_action_id=None, causality_id=f"mcp_{self.server_id}",
            created_at=now, expires_at=now + 30.0,
            parameters=dict(arguments) if isinstance(arguments, dict) else {},
            action_class=getattr(tool.required_action_class, "value", str(tool.required_action_class or "EXTERNAL_API_WRITE")),
            principal_type="AGENT",
            principal_id=actor_id,
        )
        try:
            out_model = action_gateway.execute_governed_operation(
                env,
                lambda: tool.execute(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    principal_id=actor_id,
                    args=parsed_args,
                    idempotency_key=params.get("idempotency_key"),
                ),
            )
            if hasattr(out_model, "model_dump"):
                _out_payload = out_model.model_dump()
            elif hasattr(out_model, "dict"):
                _out_payload = out_model.dict()
            else:
                import dataclasses as _dc
                _out_payload = _dc.asdict(out_model) if _dc.is_dataclass(out_model) else out_model
            res = {
                "success": True,
                "status": "SUCCEEDED",
                "output": _out_payload,
            }
        except ActionGatewayRejection as rej:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32001, "message": str(rej)},
            }

        raw_str = json.dumps(res, default=str)
        safe_output = wrap_untrusted_tool_output(
            source=f"mcp:{self.server_id}:{name}",
            id=f"call_{name}",
            content=raw_str,
        )

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": safe_output}],
                "isError": not res.get("success", False),
            },
        }


sandboxed_mcp_server = SandboxedMCPServer()
