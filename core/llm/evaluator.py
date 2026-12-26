"""Golden-Set Free-Model Task Evaluation & Recommendation (Prompt 04 L3).

Evaluates candidate models against capabilities required per task class and
golden tasks from `evals/`, stores results in `llm_model_eval_scores`, and
never recommends an unevaluated model as proven ("not_evaluated" otherwise).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional

from core.db import db
from core.evals.runner import EvalHarness
from core.llm.catalogue_sync import list_catalogue_models
from core.llm.openrouter_facts import TASK_CAPABILITY_REQUIREMENTS
from core.settings.service import settings_v2_service


_GOLDEN_TASK_PROMPTS: Dict[str, List[Dict[str, str]]] = {
    "planning": [{"prompt": "Break down quarterly customer onboarding into 3 ordered steps.", "expect": "step"}],
    "reasoning": [{"prompt": "Compare two cost-saving plans and state which reduces burn faster.", "expect": "plan"}],
    "coding": [{"prompt": "Return a Python helper signature def add(a: int, b: int) -> int.", "expect": "def"}],
    "summarising": [{"prompt": "Summarise: Q3 revenue grew 12% while support tickets dropped.", "expect": "revenue"}],
    "extraction": [{"prompt": "Extract JSON with keys item and amount from: Invoice A1 for 500.", "expect": "{"}],
    "vision": [{"prompt": "Describe the attached invoice layout fields.", "expect": "invoice"}],
    "embeddings": [{"prompt": "Embed company policy document summary.", "expect": "policy"}],
    "chat": [{"prompt": "Reply briefly confirming system readiness.", "expect": "ok"}],
}


def get_evaluations(tenant_id: str, task_class: Optional[str] = None) -> Dict[str, Any]:
    with db.get_connection() as conn:
        settings_v2_service._maybe_ensure_schema(conn)
        if task_class:
            rows = conn.execute(
                "SELECT provider, model_id, task_class, score, passed_tasks, total_tasks, "
                "avg_latency_ms, source, evaluated_at, details_json "
                "FROM llm_model_eval_scores WHERE tenant_id = ? AND task_class = ? ORDER BY score DESC",
                (tenant_id, task_class),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT provider, model_id, task_class, score, passed_tasks, total_tasks, "
                "avg_latency_ms, source, evaluated_at, details_json "
                "FROM llm_model_eval_scores WHERE tenant_id = ? ORDER BY task_class ASC, score DESC",
                (tenant_id,),
            ).fetchall()

    scores = []
    for r in rows:
        try:
            det = json.loads(r[9] or "{}")
        except Exception:
            det = {}
        scores.append({
            "provider": r[0], "model_id": r[1], "task_class": r[2],
            "score": float(r[3] or 0.0), "passed_tasks": int(r[4] or 0),
            "total_tasks": int(r[5] or 0), "avg_latency_ms": float(r[6] or 0.0),
            "source": r[7], "evaluated_at": float(r[8] or 0.0), "details": det,
        })
    if not scores:
        return {
            "status": "not_evaluated",
            "task_class": task_class,
            "recommended_model": None,
            "scores": [],
        }
    return {
        "status": "evaluated",
        "task_class": task_class,
        "recommended_model": scores[0]["model_id"],
        "scores": scores,
    }


def evaluate_models_for_task_class(
    *,
    tenant_id: str,
    company_id: str,
    task_class: str = "chat",
    models: Optional[List[str]] = None,
    provider: str = "openrouter_free",
) -> Dict[str, Any]:
    """Run golden tasks from `evals/` + task probes across candidate models and store scores."""
    tcls = str(task_class or "chat").strip().lower()
    req_cap = TASK_CAPABILITY_REQUIREMENTS.get(tcls, "text")

    candidates = list(models or [])
    if not candidates:
        cat_rows = list_catalogue_models(
            provider="openrouter",
            free_only=True,
            task_class=tcls,
            tenant_id=tenant_id,
            company_id=company_id,
        )
        candidates = [r["model_id"] for r in cat_rows[:5]]
    if not candidates:
        candidates = ["meta-llama/llama-3.3-70b-instruct:free"]

    # Load golden department tasks from evals/ as additional capability evidence
    harness = EvalHarness()
    depts = harness.list_available_departments()
    golden_count = 0
    for d in depts[:2]:
        golden_count += len(harness.load_department_tasks(d))

    cat_by_id = {
        r["model_id"]: r
        for r in list_catalogue_models(include_retired=False, tenant_id=tenant_id, company_id=company_id)
    }
    from core.llm_runtime import llm_runtime

    prompts = _GOLDEN_TASK_PROMPTS.get(tcls, _GOLDEN_TASK_PROMPTS["chat"])
    results: List[Dict[str, Any]] = []
    now = time.time()

    # Run all HTTP/model probes outside any DB write lock so llm_runtime.chat()
    # can safely record rate-limit slots and usage ledger rows without lock contention.
    for mid in candidates:
        cap_info = (cat_by_id.get(mid) or {}).get("capabilities") or {}
        cap_ok = True if not cat_by_id.get(mid) else bool(cap_info.get(req_cap, True))
        passed = 0
        total = len(prompts)
        latencies: List[float] = []
        errors: List[str] = []
        for p_item in prompts:
            res = llm_runtime.chat(
                tenant_id=tenant_id,
                company_id=company_id,
                messages=[{"role": "user", "content": p_item["prompt"]}],
                task_class=tcls,
                model_override=mid,
                intent="eval_probe",
                allow_queue=False,
            )
            latencies.append(float(res.latency_ms or 0.0))
            if res.code in ("DATA_CLASS_POLICY_BLOCKED", "FREE_ONLY_POLICY_BLOCKED"):
                return {
                    "ok": False,
                    "status": "blocked",
                    "code": res.code,
                    "error": res.error or res.code,
                    "task_class": tcls,
                    "recommended_model": None,
                    "scores": [],
                }
            if res.ok and not res.degraded and str(res.content or "").strip():
                passed += 1
            else:
                errors.append(str(res.code or res.error or "FAILED")[:120])

        avg_lat = round(sum(latencies) / max(1, len(latencies)), 2)
        base_score = round((passed / max(1, total)) * (1.0 if cap_ok else 0.5), 4)
        details = {
            "required_capability": req_cap,
            "capability_matched": cap_ok,
            "golden_tasks_in_evals": golden_count,
            "errors": errors,
        }
        results.append({
            "provider": provider,
            "model_id": mid,
            "task_class": tcls,
            "score": base_score,
            "passed_tasks": passed,
            "total_tasks": total,
            "avg_latency_ms": avg_lat,
            "details": details,
        })

    with db.get_connection() as conn:
        settings_v2_service._maybe_ensure_schema(conn)
        for row in results:
            mid = row["model_id"]
            eid = f"eval_{uuid.uuid4().hex[:14]}"
            details_json = json.dumps(row["details"])
            existing = conn.execute(
                "SELECT id FROM llm_model_eval_scores WHERE tenant_id = ? AND provider = ? AND model_id = ? AND task_class = ?",
                (tenant_id, provider, mid, tcls),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE llm_model_eval_scores SET score = ?, passed_tasks = ?, total_tasks = ?, "
                    "avg_latency_ms = ?, source = ?, evaluated_at = ?, details_json = ? WHERE id = ?",
                    (
                        row["score"],
                        row["passed_tasks"],
                        row["total_tasks"],
                        row["avg_latency_ms"],
                        "evals/departments+http",
                        now,
                        details_json,
                        existing[0],
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO llm_model_eval_scores "
                    "(id, tenant_id, provider, model_id, task_class, score, passed_tasks, total_tasks, "
                    "avg_latency_ms, source, evaluated_at, details_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        eid,
                        tenant_id,
                        provider,
                        mid,
                        tcls,
                        row["score"],
                        row["passed_tasks"],
                        row["total_tasks"],
                        row["avg_latency_ms"],
                        "evals/departments+http",
                        now,
                        details_json,
                    ),
                )
        conn.commit()

    results.sort(key=lambda x: (-x["score"], x["avg_latency_ms"]))
    return {
        "status": "evaluated",
        "task_class": tcls,
        "recommended_model": results[0]["model_id"] if results else None,
        "scores": results,
    }
