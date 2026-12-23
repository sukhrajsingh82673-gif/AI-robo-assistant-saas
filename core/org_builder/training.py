"""O7 — Corporate Training for Agents & Humans (eval gating + SOP quiz filing).

- Agents: role training programme (skill pack, practice tasks, pass mark,
  recertification cadence). Failing an evaluation sets ``is_blocked = 1``,
  blocking agent dispatch in ``WorkforceArchitecture.check_dispatch_allowed``.
- Humans: courses generated from SOPs (lesson + short quiz + completion record),
  filed in Records ``Training`` folder. No behavioral profiling of real people.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db, tenant_scope
from core.org_builder.schema import ensure_org_builder_schema


def seed_training_programmes(
    tenant_id: str,
    company_id: str,
    *,
    positions: List[Dict[str, Any]],
    sops: List[Dict[str, Any]],
    archetype_label: str,
) -> List[Dict[str, Any]]:
    ensure_org_builder_schema()
    enabled = True
    recert_days_setting = 90
    try:
        from core.settings.service import settings_v2_service
        enabled = bool(
            settings_v2_service.resolve_runtime_value(
                "training_programmes_enabled",
                tenant_id=tenant_id,
                company_id=company_id,
                default=True,
            )
        )
        cadence_val = str(
            settings_v2_service.resolve_runtime_value(
                "training_cadence",
                tenant_id=tenant_id,
                company_id=company_id,
                default="quarterly",
            )
            or "quarterly"
        ).lower()
        recert_days_setting = {"monthly": 30, "quarterly": 90, "biannual": 180, "annual": 365}.get(cadence_val, 90)
    except Exception:
        pass
    if not enabled:
        return []
    now = time.time()
    created: List[Dict[str, Any]] = []

    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        # 1. Agent training programmes (one per position)
        for pos in positions:
            existing = conn.execute(
                "SELECT * FROM training_programmes WHERE tenant_id = ? AND company_id = ? "
                "AND audience = 'AGENT' AND position_id = ? LIMIT 1",
                (tenant_id, company_id, pos["position_id"]),
            ).fetchone()
            if existing:
                created.append(_prog_to_dict(dict(existing)))
                continue
            pid = f"trn_ag_{uuid.uuid4().hex[:10]}"
            skill_pack = list(pos.get("allowed_tools") or ["records", "work_tasks"])
            practice_tasks = [
                f"Complete simulated {pos['title']} intake checklist",
                "Demonstrate escalation rule when spending limit is exceeded",
                "Cite source and mark unmeasured KPIs as 'no data yet'",
            ]
            conn.execute(
                """
                INSERT INTO training_programmes (
                    programme_id, tenant_id, company_id, audience, position_id, sop_id,
                    title, skill_pack_json, practice_tasks_json, lessons_json, quiz_json,
                    pass_mark, recert_interval_days, version, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, 'AGENT', ?, '', ?, ?, ?, '[]', '[]', 80.0, ?, 1, 1, ?, ?)
                """,
                (
                    pid,
                    tenant_id,
                    company_id,
                    pos["position_id"],
                    f"{pos['title']} — Agent Certification ({archetype_label})",
                    json.dumps(skill_pack),
                    json.dumps(practice_tasks),
                    int(recert_days_setting),
                    now,
                    now,
                ),
            )
            created.append({
                "programme_id": pid,
                "audience": "AGENT",
                "position_id": pos["position_id"],
                "title": f"{pos['title']} — Agent Certification ({archetype_label})",
                "pass_mark": 80.0,
                "recert_interval_days": int(recert_days_setting),
            })

        # 2. Human SOP courses (generated from SOPs — zero profiling)
        for sop in sops[:5]:
            existing_h = conn.execute(
                "SELECT * FROM training_programmes WHERE tenant_id = ? AND company_id = ? "
                "AND audience = 'HUMAN' AND sop_id = ? LIMIT 1",
                (tenant_id, company_id, sop["sop_id"]),
            ).fetchone()
            if existing_h:
                created.append(_prog_to_dict(dict(existing_h)))
                continue
            pid = f"trn_hm_{uuid.uuid4().hex[:10]}"
            lessons = [
                {"title": f"Purpose & Scope: {sop['title']}", "body": sop.get("purpose") or f"Standard procedure for {sop['title']}."},
                {"title": "Controls, Approvals & Exceptions", "body": "Stop and escalate to the Owner for any reserved decision or threshold breach."},
            ]
            quiz = [
                {
                    "q": f"When executing '{sop['title']}', what must happen if data is missing or an approval is reserved?",
                    "options": [
                        "Stop and escalate honestly without inventing data",
                        "Guess the missing value and proceed",
                        "Skip the control step",
                    ],
                    "answer": "A",
                }
            ]
            conn.execute(
                """
                INSERT INTO training_programmes (
                    programme_id, tenant_id, company_id, audience, position_id, sop_id,
                    title, skill_pack_json, practice_tasks_json, lessons_json, quiz_json,
                    pass_mark, recert_interval_days, version, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, 'HUMAN', '', ?, ?, '[]', '[]', ?, ?, 80.0, 180, 1, 1, ?, ?)
                """,
                (
                    pid,
                    tenant_id,
                    company_id,
                    sop["sop_id"],
                    f"SOP Course: {sop['title']}",
                    json.dumps(lessons),
                    json.dumps(quiz),
                    now,
                    now,
                ),
            )
            created.append({
                "programme_id": pid,
                "audience": "HUMAN",
                "sop_id": sop["sop_id"],
                "title": f"SOP Course: {sop['title']}",
                "pass_mark": 80.0,
                "recert_interval_days": 180,
                "correct_answers_hint": ["A"],
            })
        conn.commit()
    return created


def evaluate_agent_training(
    tenant_id: str,
    company_id: str,
    *,
    programme_id: str,
    subject_id: str,
    score: float,
    actor_id: str = "system",
) -> Dict[str, Any]:
    ensure_org_builder_schema()
    now = time.time()
    sc = float(score)
    with db.get_connection() as conn:
        prog = conn.execute(
            "SELECT * FROM training_programmes WHERE programme_id = ? AND tenant_id = ? AND company_id = ?",
            (programme_id, tenant_id, company_id),
        ).fetchone()
        if not prog:
            raise ValueError("Training programme not found in this company.")
        pass_mark = float(prog["pass_mark"] or 80.0)
        recert_days = int(prog["recert_interval_days"] or 90)
        passed = sc >= pass_mark
        status = "PASSED" if passed else "FAILED_BLOCKED"
        is_blocked = 0 if passed else 1
        expires_at = (now + recert_days * 86400.0) if passed else None
        ev_hash = hashlib.sha256(
            json.dumps({"programme_id": programme_id, "subject_id": subject_id, "score": sc, "status": status, "at": now}, sort_keys=True).encode()
        ).hexdigest()

        existing = conn.execute(
            "SELECT enrollment_id, attempts FROM training_enrollments "
            "WHERE tenant_id = ? AND company_id = ? AND programme_id = ? AND subject_id = ?",
            (tenant_id, company_id, programme_id, subject_id),
        ).fetchone()
        if existing:
            enr_id = existing["enrollment_id"]
            attempts = int(existing["attempts"] or 0) + 1
            conn.execute(
                """
                UPDATE training_enrollments SET status = ?, score = ?, attempts = ?,
                    is_blocked = ?, completed_at = ?, expires_at = ?, evidence_sha256 = ?, updated_at = ?
                WHERE enrollment_id = ?
                """,
                (status, sc, attempts, is_blocked, now, expires_at, ev_hash, now, enr_id),
            )
        else:
            enr_id = f"enr_{uuid.uuid4().hex[:12]}"
            attempts = 1
            conn.execute(
                """
                INSERT INTO training_enrollments (
                    enrollment_id, tenant_id, company_id, programme_id, subject_id,
                    subject_type, status, score, attempts, is_blocked, completed_at,
                    expires_at, evidence_sha256, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'AGENT', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (enr_id, tenant_id, company_id, programme_id, subject_id, status, sc, attempts, is_blocked, now, expires_at, ev_hash, now, now),
            )
        conn.commit()
    return {
        "enrollment_id": enr_id,
        "programme_id": programme_id,
        "subject_id": subject_id,
        "score": sc,
        "pass_mark": pass_mark,
        "passed": passed,
        "status": status,
        "is_blocked": bool(is_blocked),
        "attempts": attempts,
        "expires_at": expires_at,
        "evidence_sha256": ev_hash,
    }


def submit_human_course(
    tenant_id: str,
    company_id: str,
    *,
    programme_id: str,
    user_id: str,
    answers: List[str],
) -> Dict[str, Any]:
    """Grade human SOP course quiz (no profiling) and file completion record into Training folder."""
    ensure_org_builder_schema()
    now = time.time()
    with db.get_connection() as conn:
        prog = conn.execute(
            "SELECT * FROM training_programmes WHERE programme_id = ? AND tenant_id = ? AND company_id = ?",
            (programme_id, tenant_id, company_id),
        ).fetchone()
        if not prog:
            raise ValueError("Human training programme not found.")
        quiz = json.loads(prog["quiz_json"] or "[]")
        pass_mark = float(prog["pass_mark"] or 80.0)
        recert_days = int(prog["recert_interval_days"] or 180)
        if not quiz:
            score = 100.0
        else:
            correct = 0
            for idx, q in enumerate(quiz):
                given = str(answers[idx] if idx < len(answers) else "").strip().upper()
                if given == str(q.get("answer") or "").strip().upper():
                    correct += 1
            score = round((correct / float(len(quiz))) * 100.0, 2)
        passed = score >= pass_mark
        status = "PASSED" if passed else "ASSIGNED"
        expires_at = (now + recert_days * 86400.0) if passed else None
        ev_hash = hashlib.sha256(
            json.dumps({"programme_id": programme_id, "user_id": user_id, "score": score, "passed": passed, "at": now}, sort_keys=True).encode()
        ).hexdigest()

        existing = conn.execute(
            "SELECT enrollment_id, attempts FROM training_enrollments "
            "WHERE tenant_id = ? AND company_id = ? AND programme_id = ? AND subject_id = ?",
            (tenant_id, company_id, programme_id, user_id),
        ).fetchone()
        if existing:
            enr_id = existing["enrollment_id"]
            attempts = int(existing["attempts"] or 0) + 1
            conn.execute(
                """
                UPDATE training_enrollments SET status = ?, score = ?, attempts = ?,
                    is_blocked = 0, completed_at = ?, expires_at = ?, evidence_sha256 = ?, updated_at = ?
                WHERE enrollment_id = ?
                """,
                (status, score, attempts, now if passed else None, expires_at, ev_hash, now, enr_id),
            )
        else:
            enr_id = f"enr_{uuid.uuid4().hex[:12]}"
            attempts = 1
            conn.execute(
                """
                INSERT INTO training_enrollments (
                    enrollment_id, tenant_id, company_id, programme_id, subject_id,
                    subject_type, status, score, attempts, is_blocked, completed_at,
                    expires_at, evidence_sha256, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'HUMAN', ?, ?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (enr_id, tenant_id, company_id, programme_id, user_id, status, score, attempts, now if passed else None, expires_at, ev_hash, now, now),
            )
        conn.commit()

    record_id = ""
    if passed:
        try:
            from core.records_workspace import auto_file_record
            rec = auto_file_record(
                tenant_id=tenant_id,
                company_id=company_id,
                system_folder_name="Training",
                record_type="training",
                title=f"Training Completion — {prog['title']}",
                payload={
                    "programme_id": programme_id,
                    "subject_id": user_id,
                    "audience": "HUMAN",
                    "score": score,
                    "passed": True,
                    "evidence_sha256": ev_hash,
                    "privacy_note": "Completion record only; no behavioral profiling.",
                },
                created_by=user_id,
            )
            record_id = str((rec or {}).get("id") or "")
        except Exception:
            pass

    return {
        "enrollment_id": enr_id,
        "programme_id": programme_id,
        "score": score,
        "pass_mark": pass_mark,
        "passed": passed,
        "status": status,
        "record_document_id": record_id,
        "evidence_sha256": ev_hash,
    }


def list_training(tenant_id: str, company_id: str) -> Dict[str, Any]:
    ensure_org_builder_schema()
    with db.get_connection() as conn:
        progs = [
            _prog_to_dict(dict(r))
            for r in conn.execute(
                "SELECT * FROM training_programmes WHERE tenant_id = ? AND company_id = ? ORDER BY audience, title",
                (tenant_id, company_id),
            ).fetchall()
        ]
        enrs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM training_enrollments WHERE tenant_id = ? AND company_id = ? ORDER BY updated_at DESC",
                (tenant_id, company_id),
            ).fetchall()
        ]
    for e in enrs:
        e["is_blocked"] = bool(e.get("is_blocked"))
    return {"programmes": progs, "enrollments": enrs}


def _prog_to_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    quiz = json.loads(row.get("quiz_json") or "[]")
    return {
        "programme_id": row["programme_id"],
        "audience": row["audience"],
        "position_id": row.get("position_id") or "",
        "sop_id": row.get("sop_id") or "",
        "title": row["title"],
        "skill_pack": json.loads(row.get("skill_pack_json") or "[]"),
        "practice_tasks": json.loads(row.get("practice_tasks_json") or "[]"),
        "lessons": json.loads(row.get("lessons_json") or "[]"),
        "quiz": quiz,
        "correct_answers_hint": [q.get("answer", "A") for q in quiz] if quiz else [],
        "pass_mark": float(row.get("pass_mark") or 80.0),
        "recert_interval_days": int(row.get("recert_interval_days") or 90),
        "version": int(row.get("version") or 1),
    }
