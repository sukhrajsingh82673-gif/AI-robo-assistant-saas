"""Phase 7: prove the platform (end-to-end, soak, launch report)."""

from core.phase7.e2e import run_e2e
from core.phase7.soak import run_soak

__all__ = ["run_e2e", "run_soak"]
