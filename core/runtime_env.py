"""Single shared fail-closed runtime environment classifier.

Security rule:
  - Checks BOTH ``APP_ENV`` and ``ZONATA_ENV``.
  - Anything not explicitly declared as a dev/test environment — including
    empty/unset, unknown names, or conflicting values (e.g. ``APP_ENV=staging``
    with ``ZONATA_ENV=development``) — is treated as NON-DEV (strict).
  - Strict override flags (``ZONATA_PUBLIC_GA_MODE=1``, ``ZONATA_PRODUCTION=1``,
    ``ZONATA_STRICT_AUTH=1``) always force NON-DEV.
"""

from __future__ import annotations

import os
from typing import Tuple

DEV_ENV_VALUES = frozenset({"development", "dev", "local", "test", "testing"})
NON_DEV_ENV_VALUES = frozenset({"production", "prod", "staging", "stage", "ga", "live", "canary"})


def effective_env_values() -> Tuple[str, str]:
    """Return normalized ``(APP_ENV, ZONATA_ENV)``."""
    return (
        str(os.environ.get("APP_ENV") or "").strip().lower(),
        str(os.environ.get("ZONATA_ENV") or "").strip().lower(),
    )


def environment_label() -> str:
    """Human-readable label for diagnostics (never contains secrets)."""
    app_env, zonata_env = effective_env_values()
    parts = []
    if app_env:
        parts.append(f"APP_ENV={app_env}")
    if zonata_env:
        parts.append(f"ZONATA_ENV={zonata_env}")
    return ",".join(parts) if parts else "unknown"


def is_dev_environment() -> bool:
    """True ONLY when explicitly dev/test in every set env var and no strict flag is active."""
    if (
        str(os.environ.get("ZONATA_PUBLIC_GA_MODE") or "").strip() == "1"
        or str(os.environ.get("ZONATA_PRODUCTION") or "").strip() == "1"
        or str(os.environ.get("ZONATA_STRICT_AUTH") or "").strip() == "1"
    ):
        return False
    app_env, zonata_env = effective_env_values()
    present = [v for v in (app_env, zonata_env) if v]
    if not present:
        return False
    if any(v in NON_DEV_ENV_VALUES for v in present):
        return False
    return all(v in DEV_ENV_VALUES for v in present)


def is_dev_flag_allowed(flag_name: str = "ZONATA_ALLOW_DEV_VAULT_KEY") -> bool:
    """True ONLY in an explicit dev environment AND when the named opt-in flag is '1'."""
    return is_dev_environment() and str(os.environ.get(flag_name) or "").strip() == "1"


def has_explicit_non_dev_env() -> bool:
    """True when either APP_ENV or ZONATA_ENV names a non-dev environment (staging/prod/etc.)."""
    app_env, zonata_env = effective_env_values()
    return any(v in NON_DEV_ENV_VALUES for v in (app_env, zonata_env) if v)


def is_staging_or_prod_environment() -> bool:
    """True in staging/prod/strict or unknown env; allows ZONATA_TEST_MODE=1 only if no non-dev var is set."""
    if (
        str(os.environ.get("ZONATA_PUBLIC_GA_MODE") or "").strip() == "1"
        or str(os.environ.get("ZONATA_PRODUCTION") or "").strip() == "1"
        or str(os.environ.get("ZONATA_STRICT_AUTH") or "").strip() == "1"
    ):
        return True
    if has_explicit_non_dev_env():
        return True
    if os.environ.get("ZONATA_TEST_MODE") == "1":
        return False
    return not is_dev_environment()
