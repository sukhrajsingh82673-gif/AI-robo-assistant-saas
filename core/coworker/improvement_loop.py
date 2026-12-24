"""W4 — Governed Daily Improvement Loop (evidence-bound, PR-only, never merges).

Invariants:
  - Without a configured language model -> returns ``NOT_CONFIGURED``, 0 proposals.
  - Proposals with empty/missing evidence are DROPPED (``DROPPED_NO_EVIDENCE``).
  - Setting ``self_improvement_enabled`` defaults OFF; ``self_improvement_repo``
    defaults empty. When both are set, a PR-only proposal is prepared (never merges).
  - Protected files are flagged ``requires_fix_lane = True``.
  - Version notes are filed into Records → Reports when available.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core.coworker.computer_node import ensure_coworker_node_schema
from core.coworker.node_policy import _setting, redact_value
from core.db import db, tenant_scope


def _has_model(tenant_id: str, company_id: str) -> bool:
    try:
        from core.llm_runtime import llm_runtime
        cfg = llm_runtime.resolve_config(tenant_id=tenant_id, company_id=company_id)
        prov = str(cfg.get("provider") or "NOT_CONFIGURED").upper()
        return prov not in ("", "NOT_CONFIGURED", "NONE", "DETERMINISTIC")
    except Exception:
        return False


def _file_version_note(tenant_id: str, company_id: str, run_day: str, title: str, summary: str, ev_hash: str) -> str:
    try:
        from core.records_workspace import auto_file_record
        rec = auto_file_record(
            tenant_id=tenant_id,
            company_id=company_id,
            folder_slug="reports",
            title=f"Improvement Note ({run_day}): {title}",
            content=f"# {title}\n\nDate: {run_day}\nEvidence SHA-256: `{ev_hash}`\n\n{summary}\n",
            source_type="self_improvement",
        )
        return str((rec or {}).get("document_id") or "")
    except Exception:
        return ""


def run_improvement_loop(
    tenant_id: str,
    company_id: str,
    *,
    signals: Optional[List[Dict[str, Any]]] = None,
    run_day: Optional[str] = None,
) -> Dict[str, Any]:
    """Run one evidence-bound improvement pass (never fabricates without a model)."""
    ensure_coworker_node_schema()
    day = run_day or time.strftime("%Y-%m-%d", time.gmtime())
    now = time.time()
    raw_signals = list(signals or [])

    if not _has_model(tenant_id, company_id):
        return {
            "success": True,
            "day": day,
            "status": "NOT_CONFIGURED",
            "model_status": "NOT_CONFIGURED",
            "proposed": 0,
            "dropped_no_evidence": 0,
            "reason": "No language model configured; improvement loop will not fabricate proposals.",
        }

    # Drop any signal lacking explicit evidence_ref
    evidenced = [s for s in raw_signals if isinstance(s, dict) and str(s.get("evidence_ref") or "").strip()]
    dropped = len(raw_signals) - len(evidenced)
    if not evidenced:
        return {
            "success": True,
            "day": day,
            "status": "DROPPED_NO_EVIDENCE" if dropped > 0 else "NO_SIGNALS",
            "model_status": "CONFIGURED",
            "proposed": 0,
            "dropped_no_evidence": dropped,
            "reason": "No evidenced signals provided; proposals without evidence are dropped.",
        }

    si_enabled = bool(_setting("self_improvement_enabled", tenant_id, company_id, False))
    si_repo = str(_setting("self_improvement_repo", tenant_id, company_id, "") or "").strip()

    top = evidenced[0]
    safe_ev = redact_value(evidenced[:10])
    safe_top = redact_value(top)
    title = str(redact_value(str(safe_top.get("summary") or "Evidence-based reliability improvement")))[:120]
    target_path = str(redact_value(str(safe_top.get("target_path") or "")))
    requires_fix_lane = int(any(target_path.startswith(p) for p in ("core/", "web/", "security/", "migrations/", "api_server.py")))
    ev_hash = hashlib.sha256(json.dumps(safe_ev, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    proposal_id = f"sip_{uuid.uuid4().hex[:12]}"
    branch_name = str(redact_value(f"coworker/improve-{day}-{proposal_id[-6:]}"))
    status = "PROPOSED"
    pr_url = ""
    err_detail = str(redact_value(str(safe_top.get("error_message") or "")))[:200]
    summary = str(redact_value(
        f"Evidence-backed proposal from {len(evidenced)} signal(s). Requires fix lane: {bool(requires_fix_lane)}."
        + (f" Detail: {err_detail}" if err_detail else "")
    ))

    if si_enabled and si_repo and not requires_fix_lane:
        from core.coworker.github_pr import create_branch_commit_and_pr
        pr_title = str(redact_value(f"[Co-worker] {title}"))
        pr_body = str(redact_value(f"{summary}\n\nEvidence SHA-256: `{ev_hash}`\n\nCI and the owner decide merge."))
        pr_file_content = str(redact_value(f"# {title}\n\n{summary}\n\nEvidence: `{ev_hash}`\n"))
        gh_res = create_branch_commit_and_pr(
            tenant_id=tenant_id,
            company_id=company_id,
            repo=si_repo,
            branch=branch_name,
            title=pr_title,
            body=pr_body,
            files=[{
                "path": f"docs/reports/improvement-{day}.md",
                "content": pr_file_content,
            }],
        )
        if gh_res.get("success"):
            status = "PR_OPENED"
            pr_url = str(gh_res.get("pr_url") or "")
        else:
            status = str(gh_res.get("status") or "PROPOSED")

    rec_id = _file_version_note(tenant_id, company_id, day, title, summary, ev_hash)

    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO self_improvement_proposals (
                proposal_id, tenant_id, company_id, run_day, repo, branch_name, pr_url,
                title, summary, evidence_json, evidence_sha256, status, requires_fix_lane,
                record_doc_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proposal_id, tenant_id, company_id, day, si_repo, branch_name, pr_url,
                title, summary, json.dumps(safe_ev), ev_hash, status, requires_fix_lane,
                rec_id, now,
            ),
        )
        conn.commit()

    return {
        "success": True,
        "proposal_id": proposal_id,
        "day": day,
        "status": status,
        "model_status": "CONFIGURED",
        "proposed": 1,
        "dropped_no_evidence": dropped,
        "requires_fix_lane": bool(requires_fix_lane),
        "branch_name": branch_name,
        "pr_url": pr_url,
        "evidence_sha256": ev_hash,
        "record_doc_id": rec_id,
    }


def list_proposals(tenant_id: str, company_id: str, *, limit: int = 30) -> List[Dict[str, Any]]:
    ensure_coworker_node_schema()
    with tenant_scope(tenant_id, company_id), db.get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM self_improvement_proposals WHERE tenant_id = ? AND company_id = ? ORDER BY created_at DESC LIMIT ?",
            (tenant_id, company_id, max(1, min(int(limit or 30), 100))),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["evidence"] = json.loads(d.pop("evidence_json", "[]") or "[]")
        d["requires_fix_lane"] = bool(d.get("requires_fix_lane"))
        out.append(d)
    return out
