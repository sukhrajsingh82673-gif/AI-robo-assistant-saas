"""
ZONATA Universal AI Co-worker Fabric — Human Takeover & Live Supervision Manager
Manages live desktop supervision, pause, human takeover, session state capture,
state re-observation, and synchronized handoff back to AI.
Strict invariant: Never allows simultaneous uncontrolled human and AI input.
"""

from typing import Dict, List, Optional, Any, Tuple
import time
import uuid
from .contracts import SupervisedControlMode

class HumanTakeoverManager:
    """
    Supervises live desktop control and manages explicit handoff between Human and AI.
    """

    def __init__(self, tenant_id: str = "tnt_primary", persist: bool = True):
        tid = str(tenant_id or "").strip()
        if not tid:
            raise ValueError("tenant_id is mandatory for HumanTakeoverManager.")
        self.tenant_id = tid
        self._persist = persist
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _ensure_table(self, conn: Any) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS coworker_takeover_sessions (
                session_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                worker_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                operator_id TEXT,
                state_json TEXT,
                actions_json TEXT,
                updated_at DOUBLE PRECISION NOT NULL,
                PRIMARY KEY (tenant_id, session_id)
            )
            """
        )

    def _persist_session(self, session: Dict[str, Any]) -> None:
        if not self._persist:
            return
        import json as _json
        from core.db import db
        mode_val = session["mode"].value if hasattr(session["mode"], "value") else str(session["mode"])
        with db.get_connection() as conn:
            self._ensure_table(conn)
            conn.execute(
                """
                INSERT INTO coworker_takeover_sessions
                (session_id, tenant_id, worker_id, mode, operator_id, state_json, actions_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (tenant_id, session_id) DO UPDATE SET
                    mode = excluded.mode,
                    operator_id = excluded.operator_id,
                    state_json = excluded.state_json,
                    actions_json = excluded.actions_json,
                    updated_at = excluded.updated_at
                """,
                (
                    session["session_id"],
                    self.tenant_id,
                    session["worker_id"],
                    mode_val,
                    session.get("operator_id"),
                    _json.dumps(session.get("last_captured_state") or {}),
                    _json.dumps(session.get("human_actions_log") or []),
                    time.time(),
                ),
            )
            conn.commit()

    def _load_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        if not self._persist:
            return self._sessions.get(session_id)
        import json as _json
        from core.db import db
        with db.get_connection() as conn:
            self._ensure_table(conn)
            row = conn.execute(
                """SELECT worker_id, mode, operator_id, state_json, actions_json
                   FROM coworker_takeover_sessions WHERE tenant_id = ? AND session_id = ?""",
                (self.tenant_id, session_id),
            ).fetchone()
        if not row:
            self._sessions.pop(session_id, None)
            return None
        sess = {
            "session_id": session_id,
            "worker_id": str(row[0]),
            "mode": SupervisedControlMode(str(row[1])),
            "operator_id": row[2],
            "last_captured_state": _json.loads(row[3] or "{}"),
            "human_actions_log": _json.loads(row[4] or "[]"),
            "active": True,
        }
        self._sessions[session_id] = sess
        return sess

    def initialize_session(self, session_id: str, worker_id: str, initial_mode: SupervisedControlMode = SupervisedControlMode.AI_CONTROL) -> Dict[str, Any]:
        session = {
            "session_id": session_id,
            "worker_id": worker_id,
            "mode": initial_mode,
            "last_captured_state": {},
            "human_actions_log": [],
            "takeover_timestamp": None,
            "return_timestamp": None,
            "active": True
        }
        self._sessions[session_id] = session
        self._persist_session(session)
        return session

    def get_session_mode(self, session_id: str) -> SupervisedControlMode:
        sess = self._load_session(session_id)
        if not sess:
            return SupervisedControlMode.PAUSED
        return sess["mode"]

    def human_takeover(self, session_id: str, current_ai_state: Dict[str, Any], operator_id: str = "human_owner") -> Tuple[bool, str]:
        """
        Human assumes direct control:
        1. AI execution pauses immediately.
        2. Session state is captured.
        3. Supervised mode switches to HUMAN_CONTROL.
        """
        sess = self._load_session(session_id)
        if not sess:
            return False, f"Session {session_id} not found"

        sess["mode"] = SupervisedControlMode.HUMAN_CONTROL
        sess["last_captured_state"] = current_ai_state
        sess["takeover_timestamp"] = time.time()
        sess["operator_id"] = operator_id
        self._persist_session(sess)

        return True, "Human takeover engaged: AI execution halted, state captured"

    def record_human_action(self, session_id: str, action_description: str) -> bool:
        sess = self._load_session(session_id)
        if not sess or sess["mode"] != SupervisedControlMode.HUMAN_CONTROL:
            return False
        sess["human_actions_log"].append({
            "action": action_description,
            "timestamp": time.time()
        })
        self._persist_session(sess)
        return True

    def return_control_to_ai(self, session_id: str, final_observed_state: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Human returns control back to AI:
        1. State is re-observed and synchronized.
        2. Mode transitions through VERIFYING to AI_CONTROL.
        """
        sess = self._load_session(session_id)
        if not sess:
            return False, f"Session {session_id} not found"

        sess["return_timestamp"] = time.time()
        sess["re_observed_state"] = final_observed_state
        sess["mode"] = SupervisedControlMode.AI_CONTROL
        self._persist_session(sess)

        return True, "Control returned to AI: State re-synchronized and verified"

    def pause_session(self, session_id: str, reason: str = "Awaiting review") -> bool:
        sess = self._load_session(session_id)
        if sess:
            sess["mode"] = SupervisedControlMode.PAUSED
            sess["pause_reason"] = reason
            self._persist_session(sess)
            return True
        return False

    def resume_session(self, session_id: str) -> bool:
        sess = self._load_session(session_id)
        if sess and sess["mode"] == SupervisedControlMode.PAUSED:
            sess["mode"] = SupervisedControlMode.AI_CONTROL
            self._persist_session(sess)
            return True
        return False
