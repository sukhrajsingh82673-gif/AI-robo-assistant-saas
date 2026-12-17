"""Live LLM probe.

Proves that a configured model provider actually answers an inference call, or
reports ``UNVERIFIED`` honestly when no provider is configured. It never
invents a result and never logs credentials.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional, Tuple

from core.model_catalog import (
    DEFAULT_MODEL_NAME,
    DEFAULT_MODEL_PROVIDER,
    default_model_policy,
    resolve_model_id,
)

PROBE_PROMPT = "Reply with the single word: pong"
_OPENAI_FAMILY = {"openai", "xai", "openrouter", "openai_compatible", "vllm", "llamacpp", "ollama", "local"}


class LiveProbeError(RuntimeError):
    """Sanitized probe failure (never carries a credential)."""


def _provider_key(provider: str, env: Dict[str, str]) -> Optional[str]:
    if provider in ("google", "gemini"):
        return env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")
    return {
        "openai": env.get("OPENAI_API_KEY"),
        "anthropic": env.get("ANTHROPIC_API_KEY"),
        "xai": env.get("XAI_API_KEY"),
        "openrouter": env.get("OPENROUTER_API_KEY"),
        "openai_compatible": env.get("ZONATA_OPENAI_COMPAT_API_KEY")
        or env.get("OPENAI_COMPATIBLE_API_KEY"),
    }.get(provider)


def _local_base(provider: str, env: Dict[str, str]) -> Optional[str]:
    return {
        "openrouter": env.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1",
        "ollama": env.get("OLLAMA_BASE_URL") or env.get("OLLAMA_HOST"),
        "vllm": env.get("VLLM_BASE_URL"),
        "llamacpp": env.get("LLAMACPP_BASE_URL"),
        "local": env.get("LOCAL_LLM_BASE_URL"),
        "openai_compatible": env.get("ZONATA_OPENAI_COMPAT_BASE_URL")
        or env.get("OPENAI_COMPATIBLE_API_URL")
        or env.get("OPENAI_COMPATIBLE_BASE_URL"),
    }.get(provider)


def _sanitize(text: str, secret: Optional[str]) -> str:
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return text[:400]


def _post_json(url: str, headers: Dict[str, str], body: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _extract_text(provider: str, payload: Dict[str, Any]) -> str:
    if provider == "anthropic":
        blocks = payload.get("content") or []
        return " ".join(str(block.get("text") or "") for block in blocks if isinstance(block, dict)).strip()
    if provider in ("google", "gemini"):
        candidates = payload.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return " ".join(str(part.get("text") or "") for part in parts if isinstance(part, dict)).strip()
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return str(message.get("content") or "").strip()


def _http_infer(
    provider: str,
    model: str,
    key: Optional[str],
    timeout: float,
    env: Dict[str, str],
) -> str:
    base = _local_base(provider, env)
    try:
        if provider == "anthropic":
            payload = _post_json(
                "https://api.anthropic.com/v1/messages",
                {"x-api-key": key or "", "anthropic-version": "2023-06-01"},
                {
                    "model": model,
                    "max_tokens": 8,
                    "temperature": 0,
                    "messages": [{"role": "user", "content": PROBE_PROMPT}],
                },
                timeout,
            )
        elif provider in ("google", "gemini"):
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent?key={key}"
            )
            payload = _post_json(
                url,
                {},
                {
                    "contents": [{"parts": [{"text": PROBE_PROMPT}]}],
                    "generationConfig": {"maxOutputTokens": 8, "temperature": 0},
                },
                timeout,
            )
        else:
            if not base:
                raise LiveProbeError(f"no endpoint configured for provider '{provider}'")
            root = base.rstrip("/")
            if not root.endswith("/v1"):
                root += "/v1"
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            payload = _post_json(
                f"{root}/chat/completions",
                headers,
                {
                    "model": model,
                    "max_tokens": 8,
                    "temperature": 0,
                    "messages": [{"role": "user", "content": PROBE_PROMPT}],
                },
                timeout,
            )
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            detail = str(exc)
        raise LiveProbeError(f"HTTP {exc.code}: {_sanitize(detail, key)}") from None
    except urllib.error.URLError as exc:
        raise LiveProbeError(f"network error: {_sanitize(str(exc.reason), key)}") from None
    except TimeoutError:
        raise LiveProbeError("timeout") from None
    return _extract_text(provider, payload)


def run_live_probe(
    provider: Optional[str] = None,
    model: Optional[str] = None,
    transport: Optional[Callable[[str, str, str], str]] = None,
    timeout: float = 15.0,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Run one live inference probe and return a JSON-safe result dict.

    ``transport(provider, model, prompt) -> text`` lets tests prove the
    VERIFIED/FAILED paths without network access. With no transport and no
    configured provider the result is ``UNVERIFIED`` (never faked).
    """
    env_map = dict(os.environ if env is None else env)
    policy = default_model_policy()
    provider_name = (provider or policy.get("provider") or DEFAULT_MODEL_PROVIDER).strip().lower()
    model_name = resolve_model_id(model or policy.get("model") or DEFAULT_MODEL_NAME)
    checked_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()

    key = _provider_key(provider_name, env_map)
    if transport is None and not key and not _local_base(provider_name, env_map):
        return {
            "status": "UNVERIFIED",
            "provider": provider_name,
            "model": model_name,
            "prompt": PROBE_PROMPT,
            "reason": "no API key or endpoint configured for provider",
            "checked_at": checked_at,
            "latency_ms": None,
        }

    try:
        if transport is not None:
            text = transport(provider_name, model_name, PROBE_PROMPT)
        else:
            text = _http_infer(provider_name, model_name, key, timeout, env_map)
    except Exception as exc:  # sanitized below; never re-raise a credential
        detail = _sanitize(str(exc), key)
        return {
            "status": "FAILED",
            "provider": provider_name,
            "model": model_name,
            "prompt": PROBE_PROMPT,
            "error": type(exc).__name__,
            "detail": detail,
            "checked_at": checked_at,
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }

    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    text = str(text or "")
    answered = "pong" in text.lower()
    return {
        "status": "VERIFIED" if answered else "FAILED",
        "provider": provider_name,
        "model": model_name,
        "prompt": PROBE_PROMPT,
        "response_excerpt": text[:120],
        "checked_at": checked_at,
        "latency_ms": latency_ms,
    }


__all__ = ["LiveProbeError", "PROBE_PROMPT", "run_live_probe"]
