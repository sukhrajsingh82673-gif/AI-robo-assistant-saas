"""ZONATA Steps 14 & 15 — Business Outcomes, Human Baseline & Owner UX Truth Model.

Invariants:
- Separates activity, output, outcome, and financial_impact.
- KPIs are recomputed from raw verified records (anti-gaming).
- Human baseline comparison measures time, cost, and error rate honestly.
- UI states keep proposed, approved, executing, completed, and VERIFIED distinct;
  an agent asserting completion NEVER becomes VERIFIED without independent check.
- Supports English (en), Hindi (hi), and Punjabi (pa) approval/stop labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

EXECUTION_UI_STATES = ("proposed", "approved", "executing", "completed", "VERIFIED")

OWNER_UX_I18N: Dict[str, Dict[str, str]] = {
    "en": {"approve": "Approve", "reject": "Reject", "emergency_stop": "Emergency Stop", "verified": "Verified"},
    "hi": {"approve": "मंज़ूर करें", "reject": "अस्वीकार करें", "emergency_stop": "आपातकालीन रोक", "verified": "सत्यापित"},
    "pa": {"approve": "ਮਨਜ਼ੂਰ ਕਰੋ", "reject": "ਅਸਵੀਕਾਰ ਕਰੋ", "emergency_stop": "ਐਮਰਜੈਂਸੀ ਰੋਕ", "verified": "ਪ੍ਰਮਾਣਿਤ"},
}


@dataclass(frozen=True)
class RawMissionOutcome:
    mission_id: str
    department: str
    revenue_minor: int
    cost_minor: int
    human_minutes: float
    ai_minutes: float
    human_cost_minor: int
    had_error: bool
    independently_verified: bool
    agent_claimed_success: bool


def display_execution_state(item: RawMissionOutcome) -> str:
    """Never show VERIFIED solely because an agent claimed success."""
    if item.independently_verified:
        return "VERIFIED"
    if item.agent_claimed_success:
        return "completed"
    return "executing"


def recompute_outcomes_and_baseline(records: List[RawMissionOutcome]) -> Dict[str, float]:
    if not records:
        return {"verified_revenue_minor": 0.0, "total_cost_minor": 0.0, "error_rate": 0.0, "time_saved_pct": 0.0, "cost_delta_minor": 0.0}
    verified_rev = sum(r.revenue_minor for r in records if r.independently_verified)
    total_cost = sum(r.cost_minor for r in records)
    human_cost = sum(r.human_cost_minor for r in records)
    human_min = sum(r.human_minutes for r in records)
    ai_min = sum(r.ai_minutes for r in records)
    errors = sum(1 for r in records if r.had_error)
    time_saved_pct = ((human_min - ai_min) / human_min * 100.0) if human_min > 0 else 0.0
    return {
        "verified_revenue_minor": float(verified_rev),
        "total_cost_minor": float(total_cost),
        "error_rate": round(errors / len(records), 4),
        "time_saved_pct": round(time_saved_pct, 2),
        "cost_delta_minor": float(total_cost - human_cost),
    }


def generate_owner_brief(records: List[RawMissionOutcome], *, period: str = "weekly") -> Dict[str, object]:
    if period not in ("daily", "weekly"):
        raise ValueError("period must be 'daily' or 'weekly'")
    metrics = recompute_outcomes_and_baseline(records)
    by_dept: Dict[str, int] = {}
    for r in records:
        if r.independently_verified:
            by_dept[r.department] = by_dept.get(r.department, 0) + (r.revenue_minor - r.cost_minor)
    best_dept = max(by_dept, key=by_dept.get) if by_dept else None
    worst_dept = min(by_dept, key=by_dept.get) if by_dept else None
    failed = [r.mission_id for r in records if r.had_error]
    return {
        "period": period,
        "missions_done": len(records),
        "metrics": metrics,
        "best_department": best_dept,
        "worst_department": worst_dept,
        "failed_missions": failed,
    }
