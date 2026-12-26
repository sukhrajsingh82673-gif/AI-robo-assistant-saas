"""Live Model Catalogue Sync & Retirement Tracker (Prompt 04 L2, Rule 10).

Fetches provider `/models` endpoints (OpenRouter, Gemini, OpenAI-compatible,
Anthropic, local Ollama) strictly through ``core.net_safety.pinned_http_request``
(single DNS resolution + IP pinning, redirect validation, timeout & size caps),
persists tenant-scoped rows in ``llm_model_catalogue``, and marks removed models
``RETIRED``.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.db import db, tenant_scope
from core.llm.openrouter_facts import OPENROUTER_FACTS, PROVIDER_CONFIDENTIALITY_DEFAULTS
from core.net_safety import ResponseTooLargeError, SSRFError, pinned_http_request
from core.settings.service import settings_v2_service

_MAX_CATALOGUE_BYTES = 8 * 1024 * 1024  # 8 MiB response size cap

_BASE_URL_SETTING_KEYS = {
    "openrouter": "ai_openrouter_base_url",
    "gemini": "ai_gemini_base_url",
    "openai_compatible": "ai_openai_compatible_base_url",
    "anthropic": "ai_anthropic_base_url",
    "ollama": "ai_ollama_base_url",
}


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _fetch_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
    max_bytes: int = _MAX_CATALOGUE_BYTES,
) -> Any:
    req_hdrs = {"Accept": "application/json", "User-Agent": "zonata-catalogue-sync/1.0"}
    if headers:
        req_hdrs.update(headers)
    status, _, raw_bytes = pinned_http_request(
        url,
        method="GET",
        headers=req_hdrs,
        timeout=timeout,
        max_redirects=3,
        max_bytes=max_bytes,
        allow_loopback=False,
    )
    raw = raw_bytes.decode("utf-8", "replace")
    if status >= 400:
        raise urllib.error.HTTPError(url, status, f"HTTP {status}", {}, None)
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


def _resolve_configured_base_url(
    p_norm: str,
    explicit_base_url: Optional[str],
    tenant_id: str,
    company_id: str,
    env_var: str,
    default_url: str,
) -> str:
    if explicit_base_url is not None and str(explicit_base_url).strip():
        return str(explicit_base_url).strip().rstrip("/")
    setting_key = _BASE_URL_SETTING_KEYS.get(p_norm)
    if setting_key:
        val = settings_v2_service.resolve_runtime_value(
            setting_key, tenant_id=tenant_id, company_id=company_id
        )
        if val is not None and str(val).strip():
            return str(val).strip().rstrip("/")
    env_val = str(os.environ.get(env_var) or "").strip()
    if env_val:
        return env_val.rstrip("/")
    return str(default_url or "").strip().rstrip("/")


def sync_provider_catalogue(
    *,
    provider: str = "openrouter",
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    tenant_id: str = "tnt_primary",
    company_id: str = "comp_primary",
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """Fetch provider list endpoint, upsert ``llm_model_catalogue``, retire missing models."""
    p_norm = _normalize_provider(provider)
    tid = str(tenant_id or "tnt_primary")
    cid = str(company_id or "comp_primary")
    now = time.time()
    checked_on = _today_utc()
    headers: Dict[str, str] = {}

    with tenant_scope(tid, cid):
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
                        key_name, tenant_id=tid, company_id=cid
                    )
            except Exception:
                api_key = None

        try:
            if p_norm == "openrouter":
                resolved_base = _resolve_configured_base_url(
                    p_norm, base_url, tid, cid, "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
                )
                url = f"{resolved_base}/models" if not resolved_base.endswith("/models") else resolved_base
                source_url = OPENROUTER_FACTS["models_endpoint_url"] if "openrouter.ai" in resolved_base else url
                key = api_key or os.environ.get("OPENROUTER_API_KEY") or ""
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
                raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []
            elif p_norm == "ollama":
                resolved_base = _resolve_configured_base_url(
                    p_norm, base_url, tid, cid, "OLLAMA_BASE_URL", ""
                )
                if not resolved_base:
                    return {
                        "ok": False,
                        "status": "NOT_CONFIGURED",
                        "code": "NOT_CONFIGURED",
                        "error": "Ollama base URL is not configured (ai_ollama_base_url).",
                        "provider": p_norm,
                        "synced_count": 0,
                        "retired_models": [],
                    }
                url = f"{resolved_base}/api/tags" if not resolved_base.endswith("/api/tags") else resolved_base
                source_url = url
                raw_payload = _fetch_json(url, timeout=timeout)
                raw_items = [
                    {"id": m.get("name") or m.get("model"), "name": m.get("name") or m.get("model"), "pricing": {"prompt": "0", "completion": "0"}}
                    for m in (raw_payload.get("models") or []) if (m.get("name") or m.get("model"))
                ]
            elif p_norm == "anthropic":
                resolved_base = _resolve_configured_base_url(
                    p_norm, base_url, tid, cid, "ANTHROPIC_BASE_URL", "https://api.anthropic.com"
                )
                if resolved_base.endswith("/models"):
                    url = resolved_base
                elif resolved_base.endswith("/v1"):
                    url = f"{resolved_base}/models"
                else:
                    url = f"{resolved_base}/v1/models"
                source_url = url
                key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
                if not key:
                    return {
                        "ok": False,
                        "status": "NOT_CONFIGURED",
                        "code": "NOT_CONFIGURED",
                        "error": "Anthropic API key is not configured (ai_anthropic_api_key).",
                        "provider": p_norm,
                        "synced_count": 0,
                        "retired_models": [],
                    }
                headers["x-api-key"] = key
                headers["anthropic-version"] = "2023-06-01"
                raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
                raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []
            elif p_norm == "gemini":
                resolved_base = _resolve_configured_base_url(
                    p_norm, base_url, tid, cid, "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
                )
                key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
                if not key:
                    return {
                        "ok": False,
                        "status": "NOT_CONFIGURED",
                        "code": "NOT_CONFIGURED",
                        "error": "Gemini API key is not configured (ai_gemini_api_token).",
                        "provider": p_norm,
                        "synced_count": 0,
                        "retired_models": [],
                    }
                headers["x-goog-api-key"] = key
                url = f"{resolved_base}/models"
                source_url = url
                raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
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
            elif p_norm == "openai_compatible":
                resolved_base = _resolve_configured_base_url(
                    p_norm, base_url, tid, cid, "ZONATA_OPENAI_COMPAT_BASE_URL", ""
                )
                if not resolved_base:
                    return {
                        "ok": False,
                        "status": "NOT_CONFIGURED",
                        "code": "NOT_CONFIGURED",
                        "error": "OpenAI-compatible base URL is not configured (ai_openai_compatible_base_url).",
                        "provider": p_norm,
                        "synced_count": 0,
                        "retired_models": [],
                    }
                url = f"{resolved_base}/models" if not resolved_base.endswith("/models") else resolved_base
                source_url = url
                key = api_key or os.environ.get("OPENAI_API_KEY") or ""
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                raw_payload = _fetch_json(url, headers=headers, timeout=timeout)
                raw_items = raw_payload.get("data") if isinstance(raw_payload, dict) else []
            else:
                return {
                    "ok": False,
                    "status": "NOT_CONFIGURED",
                    "code": "NOT_CONFIGURED",
                    "error": f"Unknown provider '{p_norm}' for catalogue sync.",
                    "provider": p_norm,
                    "synced_count": 0,
                    "retired_models": [],
                }
        except SSRFError as exc:
            return {
                "ok": False,
                "status": "BLOCKED",
                "code": "SSRF_BLOCKED",
                "error": str(exc),
                "provider": p_norm,
                "synced_count": 0,
                "retired_models": [],
            }
        except ResponseTooLargeError as exc:
            return {
                "ok": False,
                "status": "ERROR",
                "code": "CATALOGUE_RESPONSE_TOO_LARGE",
                "error": str(exc),
                "provider": p_norm,
                "synced_count": 0,
                "retired_models": [],
            }
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return {
                "ok": False,
                "status": "ERROR",
                "code": "CATALOGUE_FETCH_FAILED",
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
                "provider": p_norm,
                "synced_count": 0,
                "retired_models": [],
            }

        seen_ids = set()
        synced = 0
        with db.get_connection() as conn:
            settings_v2_service._maybe_ensure_schema(conn)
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
                row_id = f"cat_{p_norm}_{uuid.uuid5(uuid.NAMESPACE_URL, f'{tid}:{p_norm}:{mid}').hex[:16]}"
                existing = conn.execute(
                    "SELECT id FROM llm_model_catalogue WHERE tenant_id = ? AND provider = ? AND model_id = ?",
                    (tid, p_norm, mid),
                ).fetchone()
                raw_meta = json.dumps({
                    k: item.get(k)
                    for k in ("id", "name", "context_length", "pricing", "supported_parameters", "architecture")
                })
                if existing:
                    conn.execute(
                        "UPDATE llm_model_catalogue SET name = ?, context_length = ?, prompt_price_per_m = ?, "
                        "completion_price_per_m = ?, is_free = ?, confidentiality_tier = ?, "
                        "supported_parameters_json = ?, capabilities_json = ?, source_url = ?, checked_on = ?, "
                        "status = 'ACTIVE', retired_at = NULL, raw_metadata_json = ?, updated_at = ? "
                        "WHERE id = ? AND tenant_id = ?",
                        (
                            str(item.get("name") or mid), ctx_len, in_price, out_price, is_free, conf_tier,
                            json.dumps(params), json.dumps(caps), source_url, checked_on,
                            raw_meta, now, existing[0], tid,
                        ),
                    )
                else:
                    conn.execute(
                        "INSERT INTO llm_model_catalogue "
                        "(id, tenant_id, provider, model_id, name, context_length, prompt_price_per_m, completion_price_per_m, "
                        "is_free, confidentiality_tier, supported_parameters_json, capabilities_json, source_url, checked_on, "
                        "status, retired_at, raw_metadata_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', NULL, ?, ?)",
                        (
                            row_id, tid, p_norm, mid, str(item.get("name") or mid), ctx_len, in_price, out_price,
                            is_free, conf_tier, json.dumps(params), json.dumps(caps), source_url, checked_on,
                            raw_meta, now,
                        ),
                    )
                synced += 1

            prev_rows = conn.execute(
                "SELECT id, model_id FROM llm_model_catalogue WHERE tenant_id = ? AND provider = ? AND status = 'ACTIVE'",
                (tid, p_norm),
            ).fetchall()
            retired_models: List[str] = []
            for prow in prev_rows:
                if prow[1] not in seen_ids:
                    conn.execute(
                        "UPDATE llm_model_catalogue SET status = 'RETIRED', retired_at = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                        (now, now, prow[0], tid),
                    )
                    retired_models.append(prow[1])
            conn.commit()

    return {
        "ok": True,
        "status": "OK",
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
    tenant_id: str = "tnt_primary",
    company_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    from core.llm.openrouter_facts import TASK_CAPABILITY_REQUIREMENTS

    tid = str(tenant_id or "tnt_primary")
    clauses = ["tenant_id = ?"]
    params: List[Any] = [tid]
    if provider:
        clauses.append("provider = ?")
        params.append(_normalize_provider(provider))
    if free_only:
        clauses.append("is_free = 1")
    if not include_retired:
        clauses.append("status = 'ACTIVE'")
    where = "WHERE " + " AND ".join(clauses)
    req_cap = TASK_CAPABILITY_REQUIREMENTS.get(str(task_class or "").strip().lower(), "")

    with tenant_scope(tid, company_id):
        with db.get_connection() as conn:
            settings_v2_service._maybe_ensure_schema(conn)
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


def is_model_retired(
    model_id: str,
    provider: Optional[str] = None,
    *,
    tenant_id: str = "tnt_primary",
    company_id: Optional[str] = None,
) -> bool:
    if not model_id:
        return False
    tid = str(tenant_id or "tnt_primary")
    with tenant_scope(tid, company_id):
        with db.get_connection() as conn:
            settings_v2_service._maybe_ensure_schema(conn)
            if provider:
                row = conn.execute(
                    "SELECT status FROM llm_model_catalogue WHERE tenant_id = ? AND provider = ? AND model_id = ?",
                    (tid, _normalize_provider(provider), model_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT status FROM llm_model_catalogue WHERE tenant_id = ? AND model_id = ? LIMIT 1",
                    (tid, model_id),
                ).fetchone()
    return bool(row and row[0] == "RETIRED")


def sync_due_catalogues(
    *,
    tenant_id: Optional[str] = None,
    company_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Called by /internal/tick daily when catalogue data is stale (> 24h) and live HTTP is allowed."""
    if os.environ.get("ZONATA_TEST_MODE") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return {"skipped": "test_mode", "synced": 0}
    tid = str(tenant_id or "tnt_primary")
    now = time.time()
    try:
        with tenant_scope(tid, company_id):
            with db.get_connection() as conn:
                settings_v2_service._maybe_ensure_schema(conn)
                row = conn.execute(
                    "SELECT MAX(updated_at) FROM llm_model_catalogue WHERE tenant_id = ? AND provider = 'openrouter'",
                    (tid,),
                ).fetchone()
            last_ts = float(row[0] or 0.0) if row else 0.0
            if (now - last_ts) < 86400.0:
                return {"skipped": "fresh", "synced": 0}
        res = sync_provider_catalogue(provider="openrouter", tenant_id=tid, company_id=company_id or "comp_primary")
        return {"synced": int(res.get("synced_count", 0)), "retired": res.get("retired_models", [])}
    except Exception as exc:
        return {"synced": 0, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
