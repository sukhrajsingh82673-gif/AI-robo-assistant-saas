"""Live Model Catalogue Sync & Retirement Tracker (Prompt 04 L2, Rule 10).

Fetches provider `/models` endpoints (OpenRouter, Gemini, OpenAI-compatible,
Anthropic, local Ollama), parses prices/context/supported_parameters, persists
rows in `llm_model_catalogue`, and marks removed models `RETIRED`.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.db import db
from core.llm.openrouter_facts import OPENROUTER_FACTS, PROVIDER_CONFIDENTIALITY_DEFAULTS
from core.settings.service import settings_v2_service

_CAP_KEYWORDS_TEXT = ("text", "chat")


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 15.0) -> Any:
    req_hdrs = {"Accept": "application/json", "User-Agent": "zonata-catalogue-sync/1.0"}
    if headers:
        req_hdrs.update(headers)
    req = urllib.request.Request(url, headers=req_hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


def _to_price_per_m(val: Any) -> float:
    try:
        f = float(val or 0.0)
        if f <= 0.0:
            return 0.0
        # OpenRouter reports USD per token (e.g. "0.00000015" = $0.15/1M)
        if f < 0.01:
            return round(f * 1_000_000.0, 6)
        return round(f, 6)
    except (TypeError, ValueError):
        return 0.0


def _infer_capabilities(provider: str, item: Dict[str, Any]) -> Dict[str, bool]:
    mid = str(item.get("id") or item.get("name") or "").lower()
    params = [str(x).lower() for x in (item.get("supported_parameters") or [])]
    arch = item.get("architecture") if isinstance(item.get("architecture"), dict) else {}
    in_mods = [str(x).lower() for x in (arch.get("input_modalities") or [])]
    modality = str(arch.get("modality") or "").lower()

    is_embed = ("embed" in mid) or ("embedding" in modality)
    is_vision = ("image" in in_mods) or ("image" in modality) or ("vl" in mid and not is_embed) or ("vision" in mid)
    supports_tools = ("tools" in params) or ("tool_choice" in params)
    supports_json = ("response_format" in params) or ("structured_outputs" in params)
    supports_reasoning = ("reasoning" in params) or ("include_reasoning" in params) or ("r1" in mid) or (":thinking" in mid)
    return {
        "text": not is_embed,
        "tools": supports_tools,
        "json_mode": supports_json or provider in ("ollama", "openai_compatible"),
        "reasoning": supports_reasoning,
        "vision": is_vision,
        "embeddings": is_embed,
    }


def _normalize_provider(provider: str) -> str:
    p = str(provider or "openrouter").strip().lower()
    if p in ("openrouter_free", "openrouter"):
        return "openrouter"
    if p in ("gemini_free", "gemini", "google"):
        return "gemini"
    return p


def sync_provider_catalogue(
    *,
    provider: str = "openrouter",
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    tenant_id: str = "tnt_primary",
    company_id: str = "comp_primary",
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """Fetch provider list endpoint, upsert `llm_model_catalogue`, retire missing models."""
    p_norm = _normalize_provider(provider)
    now = time.time()
    checked_on = _today_utc()
    headers: Dict[str, str] = {}

    if not api_key:
        try:
            key_name = {
                "openrouter": "ai_openrouter_api_key",
                "openai_compatible": "ai_openai_compatible_api_key",
                "anthropic": "ai_anthropic_api_key",
                "gemini": "ai_gemini_api_token",
            }.get(p_norm, "")
            if key_name:
                api_key = settings_v2_service.resolve_runtime_secret(
                    key_name, tenant_id=tenant_id, company_id=company_id
                )
        except Exception:
            api_key = None

    if p_norm == "openrouter":
        resolved_base = (base_url or os.environ.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/")
        url = f"{resolved_base}/models" if not resolved_base.endswith("/models") else resolved_base
        source_url = OPENROUTER_FACTS["models_endpoint_url"] if "openrouter.ai" in resolved_base else url
        key = api_key or os.environ.get("OPENROUTER_API_KEY") or ""
        if key:
            headers["Authorization"] = f"Bearer {key}"
        raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
        raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []
    elif p_norm == "ollama":
        resolved_base = (base_url or os.environ.get("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").rstrip("/")
        url = f"{resolved_base}/api/tags"
        source_url = url
        raw_payload = _fetch_json(url, timeout=timeout)
        raw_items = [
            {"id": m.get("name") or m.get("model"), "name": m.get("name") or m.get("model"), "pricing": {"prompt": "0", "completion": "0"}}
            for m in (raw_payload.get("models") or []) if (m.get("name") or m.get("model"))
        ]
    elif p_norm == "anthropic":
        resolved_base = (base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com/v1").rstrip("/")
        url = f"{resolved_base}/models"
        source_url = url
        key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
        if key:
            headers["x-api-key"] = key
            headers["anthropic-version"] = "2023-06-01"
        raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
        raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []
    elif p_norm == "gemini":
        resolved_base = (base_url or os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
        url = f"{resolved_base}/models" + (f"?key={key}" if key else "")
        source_url = f"{resolved_base}/models"
        raw_payload = _fetch_json(url, timeout=timeout)
        raw_items = [
            {
                "id": str(m.get("name") or "").replace("models/", ""),
                "name": m.get("displayName") or m.get("name") or "",
                "context_length": m.get("inputTokenLimit") or 0,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"] if "generateContent" in (m.get("supportedGenerationMethods") or []) else [],
            }
            for m in (raw_payload.get("models") or [])
        ]
    else:
        resolved_base = (base_url or os.environ.get("ZONATA_OPENAI_COMPAT_BASE_URL") or "").rstrip("/")
        if not resolved_base:
            return {"ok": False, "error": "BASE_URL_NOT_CONFIGURED", "provider": p_norm}
        url = f"{resolved_base}/models"
        source_url = url
        key = api_key or os.environ.get("OPENAI_API_KEY") or ""
        if key:
            headers["Authorization"] = f"Bearer {key}"
        raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
        raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []

    seen_ids = set()
    synced = 0
    with db.get_connection() as conn:
        settings_v2_service.ensure_schema(conn)
        for item in raw_items or []:
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            seen_ids.add(mid)
            pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
            in_price = _to_price_per_m(pricing.get("prompt"))
            out_price = _to_price_per_m(pricing.get("completion"))
            is_free = 1 if (
                p_norm == "ollama"
                or mid.endswith(":free")
                or mid == OPENROUTER_FACTS["free_models_router_id"]
                or (in_price == 0.0 and out_price == 0.0 and p_norm == "openrouter")
            ) else 0
            conf_default = PROVIDER_CONFIDENTIALITY_DEFAULTS.get(
                "openrouter_free" if (p_norm == "openrouter" and is_free) else p_norm,
                {"confidentiality_tier": "NON_CONFIDENTIAL"},
            )
            conf_tier = conf_default["confidentiality_tier"]
            if p_norm == "openrouter" and is_free:
                conf_tier = "NON_CONFIDENTIAL"
            params = [str(x) for x in (item.get("supported_parameters") or [])]
            caps = _infer_capabilities(p_norm, item)
            ctx_len = int(item.get("context_length") or 0)
            row_id = f"cat_{p_norm}_{uuid.uuid5(uuid.NAMESPACE_URL, f'{p_norm}:{mid}').hex[:16]}"
            existing = conn.execute(
                "SELECT id FROM llm_model_catalogue WHERE provider = ? AND model_id = ?",
                (p_norm, mid),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE llm_model_catalogue SET name = ?, context_length = ?, prompt_price_per_m = ?, "
                    "completion_price_per_m = ?, is_free = ?, confidentiality_tier = ?, "
                    "supported_parameters_json = ?, capabilities_json = ?, source_url = ?, checked_on = ?, "
                    "status = 'ACTIVE', retired_at = NULL, raw_metadata_json = ?, updated_at = ? WHERE id = ?",
                    (
                        str(item.get("name") or mid), ctx_len, in_price, out_price, is_free, conf_tier,
                        json.dumps(params), json.dumps(caps), source_url, checked_on,
                        json.dumps({k: item.get(k) for k in ("id", "name", "context_length", "pricing", "supported_parameters", "architecture")}),
                        now, existing[0],
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO llm_model_catalogue "
                    "(id, provider, model_id, name, context_length, prompt_price_per_m, completion_price_per_m, "
                    "is_free, confidentiality_tier, supported_parameters_json, capabilities_json, source_url, checked_on, "
                    "status, retired_at, raw_metadata_json, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, ?, ?)",
                    (
                        row_id, p_norm, mid, str(item.get("name") or mid), ctx_len, in_price, out_price,
                        is_free, conf_tier, json.dumps(params), json.dumps(caps), source_url, checked_on,
                        json.dumps({k: item.get(k) for k in ("id", "name", "context_length", "pricing", "supported_parameters", "architecture")}),
                        now,
                    ),
                )
            synced += 1

        # Mark previously ACTIVE models that disappeared as RETIRED
        prev_rows = conn.execute(
            "SELECT id, model_id FROM llm_model_catalogue WHERE provider = ? AND status = 'ACTIVE'",
            (p_norm,),
        ).fetchall()
        retired_models: List[str] = []
        for prow in prev_rows:
            if prow[1] not in seen_ids:
                conn.execute(
                    "UPDATE llm_model_catalogue SET status = 'RETIRED', retired_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, prow[0]),
                )
                retired_models.append(prow[1])
        conn.commit()

    return {
        "ok": True,
        "provider": p_norm,
        "synced_count": synced,
        "retired_models": retired_models,
        "source_url": source_url,
        "checked_on": checked_on,
    }


def list_catalogue_models(
    *,
    provider: Optional[str] = None,
    free_only: bool = False,
    task_class: Optional[str] = None,
    include_retired: bool = False,
) -> List[Dict[str, Any]]:
    from core.llm.openrouter_facts import TASK_CAPABILITY_REQUIREMENTS

    clauses = []
    params: List[Any] = []
    if provider:
        clauses.append("provider = ?")
        params.append(_normalize_provider(provider))
    if free_only:
        clauses.append("is_free = 1")
    if not include_retired:
        clauses.append("status = 'ACTIVE'")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    req_cap = TASK_CAPABILITY_REQUIREMENTS.get(str(task_class or "").strip().lower(), "")

    with db.get_connection() as conn:
        settings_v2_service.ensure_schema(conn)
        rows = conn.execute(
            f"SELECT provider, model_id, name, context_length, prompt_price_per_m, completion_price_per_m, "
            f"is_free, confidentiality_tier, supported_parameters_json, capabilities_json, source_url, "
            f"checked_on, status, retired_at, updated_at "
            f"FROM llm_model_catalogue {where} ORDER BY is_free DESC, context_length DESC, model_id ASC",
            tuple(params),
        ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            sup_params = json.loads(r[8] or "[]")
        except Exception:
            sup_params = []
        try:
            caps = json.loads(r[9] or "{}")
        except Exception:
            caps = {}
        if req_cap and not caps.get(req_cap, False):
            continue
        out.append({
            "provider": r[0],
            "model_id": r[1],
            "name": r[2],
            "context_length": int(r[3] or 0),
            "prompt_price_per_m": float(r[4] or 0.0),
            "completion_price_per_m": float(r[5] or 0.0),
            "is_free": bool(r[6]),
            "confidentiality_tier": r[7],
            "supported_parameters": sup_params,
            "capabilities": caps,
            "source_url": r[10],
            "checked_on": r[11],
            "status": r[12],
            "retired_at": r[13],
            "updated_at": float(r[14] or 0.0),
        })
    return out


def is_model_retired(model_id: str, provider: Optional[str] = None) -> bool:
    if not model_id:
        return False
    with db.get_connection() as conn:
        settings_v2_service.ensure_schema(conn)
        if provider:
            row = conn.execute(
                "SELECT status FROM llm_model_catalogue WHERE provider = ? AND model_id = ?",
                (_normalize_provider(provider), model_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT status FROM llm_model_catalogue WHERE model_id = ? LIMIT 1",
                (model_id,),
            ).fetchone()
    return bool(row and row[0] == "RETIRED")


def sync_due_catalogues() -> Dict[str, Any]:
    """Called by /internal/tick daily when catalogue data is stale (> 24h) and live HTTP is allowed."""
    if os.environ.get("ZONATA_TEST_MODE") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return {"skipped": "test_mode", "synced": 0}
    now = time.time()
    try:
        with db.get_connection() as conn:
            settings_v2_service.ensure_schema(conn)
            row = conn.execute(
                "SELECT MAX(updated_at) FROM llm_model_catalogue WHERE provider = 'openrouter'"
            ).fetchone()
        last_ts = float(row[0] or 0.0) if row else 0.0
        if (now - last_ts) < 86400.0:
            return {"skipped": "fresh", "synced": 0}
        res = sync_provider_catalogue(provider="openrouter")
        return {"synced": int(res.get("synced_count", 0)), "retired": res.get("retired_models", [])}
    except Exception as exc:
        return {"synced": 0, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
