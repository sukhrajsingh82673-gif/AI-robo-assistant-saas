"""Pilot launch readiness summary.

Reports the real pilot cap, SMTP, OAuth, and browser state. Nothing here
invents a connection: an unset provider is reported as not configured.
"""

from __future__ import annotations

import os
from typing import Any, Dict


def _pilot_mode() -> bool:
    return (
        os.environ.get("ZONATA_PUBLIC_GA_MODE", "0") != "1"
        and os.environ.get("ZONATA_RESTRICTED_PILOT_MODE", "1") == "1"
    )


def _active_orgs() -> int:
    try:
        from core.db import db

        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM pilot_organizations WHERE status = 'ACTIVE'"
            ).fetchone()
        if row is None:
            return 0
        return int(row[0] if isinstance(row, (tuple, list)) else row["COUNT(*)"])
    except Exception:
        return 0


def pilot_readiness() -> Dict[str, Any]:
    pilot = _pilot_mode()
    max_orgs = int(os.environ.get("MAX_DESIGN_PARTNER_ORGS", "3" if pilot else "100"))
    active = _active_orgs()

    smtp_host = (
        os.environ.get("ZONATA_SMTP_HOST") or os.environ.get("SMTP_HOST") or ""
    ).strip()
    oauth_ready = bool(
        (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
        and (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    )

    try:
        from core.capability_probe import probe_browser

        browser_status = probe_browser().to_dict().get("status")
    except Exception:
        browser_status = "FAILED"

    return {
        "release_scope": "RESTRICTED_PILOT" if pilot else "PUBLIC_GA",
        "pilot": {
            "mode": pilot,
            "max_orgs": max_orgs,
            "active_orgs": active,
            "available_slots": max(0, max_orgs - active),
            "at_capacity": active >= max_orgs,
        },
        "smtp": {"configured": bool(smtp_host)},
        "oauth": {
            "google_configured": oauth_ready,
            "mode": "GOOGLE" if oauth_ready else "PASSWORD_ONLY",
        },
        "browser": {
            "status": browser_status,
            "available": browser_status == "OK",
        },
    }


__all__ = ["pilot_readiness"]
