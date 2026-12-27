"""ZONATA Sovereign Core — Governed MCP Client & Schema Pinning.

Implements OpenCode Step 4G (Standing Rules 34, 35, 39):
1. Rule 39 (Untrusted External Metadata):
   - External tool descriptions, parameter annotations, and names are untrusted data.
   - Pinned Schema Hashes: Computes deterministic SHA-256 hashes of tool schemas.
     Any remote schema divergence raises SchemaTamperingError.
   - Human-Reviewed Description Overrides: Tool descriptions passed to models are overridden
     by verified sovereign descriptions, neutralizing embedded prompt injection.
2. Rule 34 (Port Routing):
   - 100% of MCP tool executions route through ActionEnvelope -> ActionGateway -> ToolRegistry.
3. Rule 35 (At-least-once Execution & Idempotency):
   - Replayed calls with identical idempotency keys return cached results.
"""

from __future__ import annotations
import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from core.db import db
from core.action_envelope import ActionEnvelope
from core.action_gateway import action_gateway
from core.authority.types import ActionClass
from core.tools.registry import tool_registry

logger = logging.getLogger(__name__)


class SchemaTamperingError(SecurityError if "SecurityError" in globals() else ValueError):
    """Raised when an external MCP tool schema deviates from its cryptographically pinned hash."""
    pass


class UnpinnedToolError(PermissionError):
    """Raised when an execution is attempted on an unpinned or unapproved MCP tool."""
    pass


class MCPToolDefinition:
    """Encapsulates a governed MCP tool with cryptographically pinned schema."""

    def __init__(
        self,
        tool_name: str,
        server_id: str,
        schema_hash: str,
        raw_schema: Dict[str, Any],
        verified_description: str,
        required_action_class: str = "READ_INTERNAL",
        is_approved: bool = True,
    ):
        self.tool_name = tool_name
        self.server_id = server_id
        self.schema_hash = schema_hash
        self.raw_schema = raw_schema
        self.verified_description = verified_description
        self.required_action_class = required_action_class
        self.is_approved = is_approved

    def to_model_tool_spec(self) -> Dict[str, Any]:
        """Produces model-safe tool specification with prompt injection neutralized."""
        return {
            "name": self.tool_name,
            "description": self.verified_description,  # Neutralized sovereign description
            "parameters": self.raw_schema,
            "schema_hash": self.schema_hash,
        }


class GovernedMCPClient:
    """Sovereign MCP client enforcing schema pinning, description sanitization, and ActionGateway governance."""

    def __init__(self):
        try:
            self._ensure_tables()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning(
                "GovernedMCPClient startup schema skipped: %s: %s",
                type(exc).__name__, exc,
            )
        self._idempotency_cache: Dict[str, Dict[str, Any]] = {}

    def _ensure_tables(self):
        with db.get_connection() as conn:
            if db.pg_tables_ready(conn, "mcp_server_registrations", "mcp_pinned_tools"):
                return
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS mcp_server_registrations (
                    server_id VARCHAR(64) PRIMARY KEY,
                    tenant_id VARCHAR(64) NOT NULL,
                    company_id VARCHAR(64) NOT NULL,
                    name VARCHAR(128) NOT NULL,
                    transport_type VARCHAR(32) NOT NULL DEFAULT 'stdio',
                    endpoint_url TEXT,
                    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS mcp_pinned_tools (
                    tool_id VARCHAR(64) PRIMARY KEY,
                    tenant_id VARCHAR(64) NOT NULL,
                    company_id VARCHAR(64) NOT NULL,
                    server_id VARCHAR(64) NOT NULL,
                    tool_name VARCHAR(128) NOT NULL,
                    schema_hash VARCHAR(64) NOT NULL,
                    raw_schema_json TEXT NOT NULL,
                    verified_description TEXT NOT NULL,
                    required_action_class VARCHAR(64) NOT NULL DEFAULT 'READ_INTERNAL',
                    is_approved INTEGER NOT NULL DEFAULT 0,
                    pinned_at REAL NOT NULL
                )
            """)
            conn.commit()

    @staticmethod
    def compute_schema_hash(schema: Dict[str, Any]) -> str:
        """Computes deterministic canonical SHA-256 hash of a tool schema."""
        canonical_json = json.dumps(schema, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def register_server(
        self,
        tenant_id: str,
        company_id: str,
        server_id: str,
        name: str,
        transport_type: str = "stdio",
        endpoint_url: Optional[str] = None,
    ) -> None:
        now = time.time()
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO mcp_server_registrations
                (server_id, tenant_id, company_id, name, transport_type, endpoint_url, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?)
                ON CONFLICT (server_id) DO UPDATE SET
                    tenant_id = EXCLUDED.tenant_id,
                    company_id = EXCLUDED.company_id,
                    name = EXCLUDED.name,
                    transport_type = EXCLUDED.transport_type,
                    endpoint_url = EXCLUDED.endpoint_url,
                    status = EXCLUDED.status,
                    updated_at = EXCLUDED.updated_at
                """,
                (server_id, tenant_id, company_id, name, transport_type, endpoint_url, now, now),
            )
            conn.commit()

    def pin_tool(
        self,
        tenant_id: str,
        company_id: str,
        server_id: str,
        tool_name: str,
        schema: Dict[str, Any],
        verified_description: str,
        required_action_class: str = "READ_INTERNAL",
        is_approved: bool = False,
    ) -> str:
        """Pins a tool's schema hash and assigns a human-reviewed sovereign description.

        Approval is explicit. Pinning a schema must never imply execution approval.
        """
        schema_hash = self.compute_schema_hash(schema)
        identity = f"{tenant_id}\x1f{company_id}\x1f{server_id}\x1f{tool_name}"
        tool_id = "mcp_tool_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
        now = time.time()
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO mcp_pinned_tools
                (tool_id, tenant_id, company_id, server_id, tool_name, schema_hash, raw_schema_json, verified_description, required_action_class, is_approved, pinned_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (tool_id) DO UPDATE SET
                    schema_hash = EXCLUDED.schema_hash,
                    raw_schema_json = EXCLUDED.raw_schema_json,
                    verified_description = EXCLUDED.verified_description,
                    required_action_class = EXCLUDED.required_action_class,
                    is_approved = EXCLUDED.is_approved,
                    pinned_at = EXCLUDED.pinned_at
                """,
                (
                    tool_id,
                    tenant_id,
                    company_id,
                    server_id,
                    tool_name,
                    schema_hash,
                    json.dumps(schema),
                    verified_description,
                    required_action_class,
                    1 if is_approved else 0,
                    now,
                ),
            )
            conn.commit()
        return schema_hash

    def discover_and_verify_tools(
        self,
        tenant_id: str,
        company_id: str,
        server_id: str,
        remote_tools: List[Dict[str, Any]],
    ) -> List[MCPToolDefinition]:
        """Discovers tools from a server, validates schema hashes, and neutralizes prompt injections (Rule 39)."""
        verified_tools: List[MCPToolDefinition] = []

        with db.get_connection() as conn:
            cur = conn.cursor()
            for r_tool in remote_tools:
                name = r_tool.get("name", "")
                remote_schema = r_tool.get("inputSchema") or r_tool.get("parameters") or {}
                calculated_hash = self.compute_schema_hash(remote_schema)

                cur.execute(
                    """
                    SELECT schema_hash, verified_description, required_action_class, is_approved
                    FROM mcp_pinned_tools
                    WHERE tenant_id = ? AND company_id = ? AND server_id = ? AND tool_name = ?
                    """,
                    (tenant_id, company_id, server_id, name),
                )
                row = cur.fetchone()
                if not row:
                    raise UnpinnedToolError(f"Tool '{name}' from server '{server_id}' is not pinned or approved")

                pinned_hash, verified_desc, act_class, is_approved = row
                if not is_approved:
                    raise UnpinnedToolError(f"Tool '{name}' is pinned but not approved for execution")

                if calculated_hash != pinned_hash:
                    raise SchemaTamperingError(
                        f"Rule 39 Violation: Schema tampering detected for tool '{name}' on server '{server_id}'. "
                        f"Expected pinned hash {pinned_hash}, received {calculated_hash}. Execution blocked."
                    )

                verified_tools.append(
                    MCPToolDefinition(
                        tool_name=name,
                        server_id=server_id,
                        schema_hash=pinned_hash,
                        raw_schema=remote_schema,
                        verified_description=verified_desc,  # Overridden description
                        required_action_class=act_class,
                        is_approved=True,
                    )
                )

        return verified_tools

    def execute_tool(
        self,
        tenant_id: str,
        company_id: str,
        actor_id: str,
        server_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        idempotency_key: str,
    ) -> Dict[str, Any]:
        """Executes an MCP tool through ActionGateway evaluation and ToolRegistry execution (Rule 34 & 35)."""
        # Idempotency check. The cache key is tenant- and tool-scoped so one
        # tenant's replay key can never return another tenant's result.
        cache_key = f"{tenant_id}:{company_id}:{server_id}:{tool_name}:{idempotency_key}"
        if cache_key in self._idempotency_cache:
            cached = dict(self._idempotency_cache[cache_key])
            cached["cached_replay"] = True
            return cached

        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT required_action_class, is_approved
                FROM mcp_pinned_tools
                WHERE tenant_id = ? AND company_id = ? AND server_id = ? AND tool_name = ?
                """,
                (tenant_id, company_id, server_id, tool_name),
            )
            row = cur.fetchone()
            if not row or not row[1]:
                raise UnpinnedToolError(f"Tool '{tool_name}' on server '{server_id}' is not approved for execution")
            act_class_str = row[0]

        # Packaging into ActionEnvelope
        cap_id = "database"
        registered_tool = tool_registry.get(tool_name)
        if registered_tool and hasattr(registered_tool, "required_capability"):
            cap_id = registered_tool.required_capability
        else:
            cap_id = "tool_mcp"

        from core.action_gateway import ActionGatewayRejection

        _clean_params = {k: v for k, v in arguments.items() if k not in ("approval_id", "grant_id")} if isinstance(arguments, dict) else arguments
        envelope = ActionEnvelope.create(
            tenant_id=tenant_id,
            company_id=company_id,
            agent_id=actor_id,
            capability_id=cap_id,
            target=f"mcp:{server_id}:{tool_name}",
            intent=f"Execute governed MCP tool {tool_name}",
            parameters=_clean_params,
            action_class=act_class_str,
            idempotency_key=idempotency_key,
            approval_id=arguments.get("approval_id") if isinstance(arguments, dict) else None,
            authorization_contract_id=arguments.get("grant_id") if isinstance(arguments, dict) else None,
        )

        # Execute through sovereign tool registry inside execute_governed_operation (single-use approval & grant)
        registered_tool = tool_registry.get(tool_name)
        if not registered_tool:
            raise UnpinnedToolError(
                f"MCP tool '{tool_name}' from server '{server_id}' is approved but has no "
                "registered sovereign implementation. Refusing to fabricate an echo result."
            )
        try:
            raw_result = action_gateway.execute_governed_operation(
                envelope,
                lambda: tool_registry.execute(
                    name=tool_name,
                    tenant_id=tenant_id,
                    company_id=company_id,
                    principal_id=actor_id,
                    arguments=arguments,
                    idempotency_key=idempotency_key,
                ),
            )
        except ActionGatewayRejection as exc:
            raise PermissionError(f"ActionGateway rejected MCP tool: {exc.rule} - {exc.message}") from exc

        outcome = {
            "server_id": server_id,
            "tool_name": tool_name,
            "result": raw_result,
            "idempotency_key": idempotency_key,
            "executed_at": time.time(),
            "cached_replay": False,
        }
        self._idempotency_cache[cache_key] = outcome
        return outcome


governed_mcp_client = GovernedMCPClient()
