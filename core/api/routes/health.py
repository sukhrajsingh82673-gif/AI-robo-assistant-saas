"""Public health, liveness, readiness, and Agent Factory probe routes (Step 1).

Extracted verbatim from ``api_server.py`` with identical paths, status codes,
headers, and response payloads.
"""

from __future__ import annotations

from typing import Any


def dispatch_public_health_get(handler: Any, path: str) -> bool:
    """Handles public GET health/readiness endpoints. Returns True if handled."""
    # ZONATA Agent Factory (public health & readiness only; all other AF routes require verified auth_context)
    if path in ("/api/v8/agent-factory/health", "/api/v8/agent-factory/ready"):
        from agent_factory.api.routes import AgentFactoryRouter

        status, data, resp_headers = AgentFactoryRouter(initialize_schema=False).dispatch(
            "GET", path, dict(handler.headers), b"", None
        )
        handler._send_json(data, status=status, headers=resp_headers)
        return True

    # Standard Health & Liveness Endpoints (Public)
    if path == "/readyz":
        from core.baseline.health import check_readiness
        from core.free_tier_guard import check_free_tier

        code, payload = check_readiness()
        if isinstance(payload, dict):
            payload["free_tier"] = check_free_tier()
        handler._send_json(payload, status=code)
        return True

    if path in ("/health", "/healthz", "/livez", "/api/v1/health"):
        from core.baseline.health import check_liveness

        code, payload = check_liveness()
        handler._send_json(payload, status=code)
        return True

    return False
