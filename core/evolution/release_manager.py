"""Phase 6 self-improvement: governed release manager.

A seeded production failure may only reach a *proposed* fix through the
existing ``SelfEvolutionPipeline`` (static analysis -> security -> digital twin
-> dual control). This module never hot-edits code, never lets the loop change
evaluation/gate/authority code, refuses reverse engineering, versions releases
(MAJOR.MINOR.PATCH) and auto-rolls-back a release that makes metrics worse.

``EVOLUTION_ENABLED`` stays off by default; the loop cannot run unless an owner
explicitly enables it *and* the evolution kill switch is not active.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db
from core.evolution import SelfEvolutionPipeline
from core.evolution.safety import EvolutionSafetyEngine, EvolutionSuspendedError

FORBIDDEN_TARGET_MARKERS = (
    "core/evals/",
    "evals/",
    "core/gates/",
    "gates/",
    "core/authority/",
    "authority/",
    "core/readiness/",
    "launch_gate",
    "core/evolution.py",
    "core/evolution/",
    "core/autonomy_governor.py",
    "core/auth.py",
    "control_kernel",
    "evidence_ledger",
    "security/protected_paths",
    "migrations/",
    "api_server.py",
)

REVERSE_ENGINEERING_MARKERS = (
    "decompile",
    "disassembl",
    "reverse engineer",
    "reverse_engineer",
    "proprietary source",
    "vendor binary",
    "scrape vendor",
    "extract vendor source",
)

_RELEASE_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS evolution_releases (
        release_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        component TEXT NOT NULL,
        version TEXT NOT NULL,
        proposal_id TEXT,
        failure_id TEXT,
        stage TEXT NOT NULL,
        status TEXT NOT NULL,
        proposal_json TEXT NOT NULL DEFAULT '{}',
        metrics_before_json TEXT NOT NULL DEFAULT '{}',
        metrics_after_json TEXT NOT NULL DEFAULT '{}',
        rollback_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        activated_at REAL,
        rolled_back_at REAL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_evolution_releases_component ON evolution_releases(component, created_at)",
]


class ForbiddenSelfModificationError(PermissionError):
    """Raised when a proposal targets evaluation, gates, authority, or the loop itself."""


def _now() -> float:
    return time.time()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _loads(value: Optional[str], default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def evolution_flag_enabled() -> bool:
    return os.environ.get("EVOLUTION_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


def is_forbidden_target(target_component: str) -> bool:
    lowered = str(target_component or "").lower()
    return any(marker in lowered for marker in FORBIDDEN_TARGET_MARKERS)


def assert_not_reverse_engineering(failure: Dict[str, Any]) -> None:
    blob = " ".join(str(v) for v in (failure or {}).values()).lower()
    for marker in REVERSE_ENGINEERING_MARKERS:
        if marker in blob:
            raise ForbiddenSelfModificationError(
                f"clean-room refusal: reverse engineering / proprietary source ('{marker}') is forbidden"
            )


def _parse_version(version: str) -> List[int]:
    parts = str(version or "0.0.0").split(".")
    nums = []
    for part in (parts + ["0", "0", "0"])[:3]:
        try:
            nums.append(int(part))
        except ValueError:
            nums.append(0)
    return nums


def _bump(version: str, bump: str) -> str:
    major, minor, patch = _parse_version(version)
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return f"{major}.{minor}.{patch}"


class ReleaseManager:
    def __init__(self, safety_engine: Optional[EvolutionSafetyEngine] = None):
        self.safety = safety_engine or EvolutionSafetyEngine()
        with db.get_connection() as conn:
            if not (hasattr(db, "pg_tables_ready") and db.pg_tables_ready(conn, "evolution_releases")):
                for statement in _RELEASE_SCHEMA:
                    conn.execute(statement)
                conn.commit()

    # -------------------------------------------------------------- guards
    def _ensure_enabled(self, company_id: Optional[str] = None) -> None:
        if not evolution_flag_enabled():
            raise EvolutionSuspendedError("EVOLUTION_ENABLED is off (default). Self-improvement is disabled.")
        self.safety.check_evolution_permitted(company_id)

    # ------------------------------------------------------------ releases
    def next_version(self, component: str, bump: str = "patch") -> str:
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT version FROM evolution_releases WHERE component=? ORDER BY created_at DESC LIMIT 1",
                (component,),
            ).fetchone()
        return _bump(row["version"] if row else "0.0.0", bump)

    def get_release(self, release_id: str) -> Optional[Dict[str, Any]]:
        with db.get_connection() as conn:
            row = conn.execute("SELECT * FROM evolution_releases WHERE release_id=?", (release_id,)).fetchone()
        if not row:
            return None
        release = dict(row)
        for key in ("proposal_json", "metrics_before_json", "metrics_after_json", "rollback_json"):
            release[key.replace("_json", "")] = _loads(release.pop(key, "{}"), {})
        return release

    def list_releases(self, component: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT * FROM evolution_releases"
        clauses, params = [], []
        if component:
            clauses.append("component=?")
            params.append(component)
        if status:
            clauses.append("status=?")
            params.append(status)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at"
        with db.get_connection() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def _persist_proposal(
        self,
        tenant_id: str,
        component: str,
        version: str,
        proposal: Dict[str, Any],
        failure_id: Optional[str],
    ) -> str:
        release_id = f"rel_{uuid.uuid4().hex[:12]}"
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO evolution_releases (release_id, tenant_id, component, version, proposal_id, "
                "failure_id, stage, status, proposal_json, metrics_before_json, metrics_after_json, "
                "rollback_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    release_id,
                    tenant_id,
                    component,
                    version,
                    proposal.get("proposal_id"),
                    failure_id,
                    proposal.get("stage", "DUAL_CONTROL"),
                    "DUAL_CONTROL",
                    _json(proposal),
                    "{}",
                    "{}",
                    "{}",
                    _now(),
                ),
            )
            conn.commit()
        return release_id

    def propose_from_failure(
        self,
        tenant_id: str,
        proposer_agent_id: str,
        failure: Dict[str, Any],
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Turns a seeded failure into a dual-control proposal. Never activates."""
        self._ensure_enabled(company_id)
        assert_not_reverse_engineering(failure)
        component = str(failure.get("component") or "").strip()
        if not component:
            raise ValueError("failure must name the target component")
        if is_forbidden_target(component):
            raise ForbiddenSelfModificationError(
                f"refusing to self-modify evaluation/gate/authority path: {component}"
            )
        symptom = failure.get("symptom") or failure.get("error") or "observed failure"
        diff_payload = failure.get("diff_payload") or f"proposed minimal fix for: {symptom}"
        proposal = SelfEvolutionPipeline.submit_proposal(
            tenant_id=tenant_id,
            proposer_agent_id=proposer_agent_id,
            target_component=component,
            patch_description=f"Fix seeded failure {failure.get('failure_id', '')}: {symptom}",
            diff_payload=diff_payload,
        )
        proposal = SelfEvolutionPipeline.execute_audit_stages(proposal)
        proposal["failure_id"] = failure.get("failure_id")
        version = self.next_version(component, "patch")
        release_id = self._persist_proposal(tenant_id, component, version, proposal, failure.get("failure_id"))
        return {
            "release_id": release_id,
            "version": version,
            "status": "DUAL_CONTROL",
            "stage": proposal.get("stage"),
            "target_component": component,
            "requires_dual_human_control": bool(proposal.get("governance_protected_target")),
            "proposal": proposal,
        }

    def activate_with_human_authority(
        self,
        release_id: str,
        approver_one: Dict[str, Any],
        approver_two: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        release = self.get_release(release_id)
        if not release:
            raise KeyError(f"unknown release: {release_id}")
        if release["status"] not in ("DUAL_CONTROL", "PROPOSED"):
            return {"success": False, "error": f"release is {release['status']}, not awaiting approval"}
        proposal = dict(release["proposal"])
        result = SelfEvolutionPipeline.authorize_and_activate(proposal, approver_one, approver_two)
        if not result.get("success"):
            return result
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE evolution_releases SET status='ACTIVE', stage='ACTIVATED', proposal_json=?, "
                "activated_at=? WHERE release_id=?",
                (_json(proposal), _now(), release_id),
            )
            conn.commit()
        return {**result, "release_id": release_id, "version": release["version"]}

    @staticmethod
    def _is_worse(before: Dict[str, Any], after: Dict[str, Any]) -> List[str]:
        reasons: List[str] = []
        for metric in ("error_rate", "incidents"):
            if float(after.get(metric, 0.0) or 0.0) > float(before.get(metric, 0.0) or 0.0):
                reasons.append(f"{metric} increased")
        if float(after.get("eval_score", 0.0) or 0.0) < float(before.get("eval_score", 0.0) or 0.0):
            reasons.append("eval_score decreased")
        before_latency = float(before.get("p95_latency_ms", 0.0) or 0.0)
        after_latency = float(after.get("p95_latency_ms", 0.0) or 0.0)
        if before_latency > 0 and after_latency > before_latency * 1.10:
            reasons.append("p95_latency_ms regressed >10%")
        return reasons

    def evaluate_release(
        self,
        release_id: str,
        metrics_before: Dict[str, Any],
        metrics_after: Dict[str, Any],
    ) -> Dict[str, Any]:
        release = self.get_release(release_id)
        if not release:
            raise KeyError(f"unknown release: {release_id}")
        reasons = self._is_worse(metrics_before or {}, metrics_after or {})
        if reasons:
            rollback = {
                "rolled_back_to": release["version"],
                "reasons": reasons,
                "restored_component": release["component"],
            }
            with db.get_connection() as conn:
                conn.execute(
                    "UPDATE evolution_releases SET status='ROLLED_BACK', metrics_before_json=?, "
                    "metrics_after_json=?, rollback_json=?, rolled_back_at=? WHERE release_id=?",
                    (_json(metrics_before), _json(metrics_after), _json(rollback), _now(), release_id),
                )
                conn.commit()
            return {"status": "ROLLED_BACK", "release_id": release_id, "reasons": reasons, "rollback": rollback}
        with db.get_connection() as conn:
            conn.execute(
                "UPDATE evolution_releases SET status='ACTIVE', metrics_before_json=?, metrics_after_json=? "
                "WHERE release_id=?",
                (_json(metrics_before), _json(metrics_after), release_id),
            )
            conn.commit()
        return {"status": "ACTIVE", "release_id": release_id, "reasons": []}


__all__ = [
    "ForbiddenSelfModificationError",
    "ReleaseManager",
    "assert_not_reverse_engineering",
    "evolution_flag_enabled",
    "is_forbidden_target",
]
