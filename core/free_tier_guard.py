"""Free-tier guard.

The product runs on $0 hosting (Render free + Neon free) until the owner moves
it to a paid plan. Free instances sleep, have 512 MB RAM and a small database,
so runaway work must be refused instead of crashing the service.

`ZONATA_PROFILE` selects the limits: `free` (default) or `paid`.
"""

from __future__ import annotations

import os
from typing import Any, Dict

PROFILES: Dict[str, Dict[str, Any]] = {
    "free": {
        "max_request_body_mb": 10,
        "max_upload_mb": 40,
        "max_export_rows": 50_000,
        "max_concurrent_ticks": 1,
        "max_db_connections": 8,
        "sleep_after_idle_minutes": 15,
        "durable_disk": False,
        "external_scheduler": True,
    },
    "paid": {
        "max_request_body_mb": 64,
        "max_upload_mb": 512,
        "max_export_rows": 1_000_000,
        "max_concurrent_ticks": 4,
        "max_db_connections": 50,
        "sleep_after_idle_minutes": 0,
        "durable_disk": True,
        "external_scheduler": False,
    },
}


class FreeTierLimitExceeded(Exception):
    def __init__(self, metric: str, value: Any, limit: Any):
        self.metric = metric
        self.value = value
        self.limit = limit
        super().__init__(f"{metric}={value} exceeds {limit} on the free profile")


def active_profile() -> str:
    profile = (os.environ.get("ZONATA_PROFILE") or "free").strip().lower()
    return profile if profile in PROFILES else "free"


def limits(profile: str | None = None) -> Dict[str, Any]:
    return dict(PROFILES[(profile or active_profile())])


def check_free_tier(profile: str | None = None) -> Dict[str, Any]:
    profile = profile or active_profile()
    return {
        "profile": profile,
        "limits": limits(profile),
        "enforced": profile == "free",
    }


def enforce(metric: str, value: Any, profile: str | None = None) -> None:
    """Refuse work beyond the active profile's limit."""
    limit = limits(profile).get(metric)
    if limit is None:
        return
    if isinstance(limit, bool) or not isinstance(limit, (int, float)):
        return
    if value > limit:
        raise FreeTierLimitExceeded(metric, value, limit)
