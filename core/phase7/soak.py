"""Phase 7 soak wrapper around the existing endurance harness.

The real acceptance is a 7-day soak. Here we can only run a short, honest
sample; the report states ``full_7_day_completed`` so nobody mistakes a short
run for the real gate.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import pathlib
import shutil
import tempfile
import time
from typing import Any, Dict

SEVEN_DAYS_SECONDS = 7 * 24 * 3600


def _load_harness_module():
    path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "run_soak_harness.py"
    spec = importlib.util.spec_from_file_location("_step11_soak_harness", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    logging.getLogger("soak_harness").setLevel(logging.WARNING)
    return module


def run_soak(duration_hours: float = 0.0002, interval_seconds: float = 0.01) -> Dict[str, Any]:
    module = _load_harness_module()
    # Keep the coworker autonomy sidecar out of the tracked storage/ directory.
    scratch = tempfile.mkdtemp(prefix="zonata_soak_")
    previous_sidecar = os.environ.get("ZONATA_AUTONOMY_STATE_DB")
    os.environ["ZONATA_AUTONOMY_STATE_DB"] = os.path.join(scratch, "autonomy_state.db")
    harness = module.SoakHarness(duration_hours=duration_hours, interval_seconds=interval_seconds)
    exit_code = 0
    started = time.time()
    try:
        harness.run()
    except SystemExit as exc:  # the harness exits with 0/1 at the end
        exit_code = int(exc.code or 0)
    finally:
        if previous_sidecar is None:
            os.environ.pop("ZONATA_AUTONOMY_STATE_DB", None)
        else:
            os.environ["ZONATA_AUTONOMY_STATE_DB"] = previous_sidecar
        shutil.rmtree(scratch, ignore_errors=True)
    elapsed = time.time() - (harness.start_time or started)
    final_memory_kb = harness.get_memory_usage_kb()
    initial_memory_kb = harness.initial_memory_kb or final_memory_kb
    drift_pct = ((final_memory_kb - initial_memory_kb) / max(1, initial_memory_kb)) * 100.0
    observed = max(elapsed, 0.0)
    status = "PASS" if exit_code == 0 and harness.errors_encountered == 0 else "FAIL"
    return {
        "status": status,
        "mode": "FULL_7_DAY" if observed >= SEVEN_DAYS_SECONDS else "SHORT_SAMPLE",
        "observed_duration_seconds": round(observed, 3),
        "full_7_day_completed": observed >= SEVEN_DAYS_SECONDS,
        "cycles": harness.cycles_completed,
        "errors": harness.errors_encountered,
        "initial_memory_kb": initial_memory_kb,
        "final_memory_kb": final_memory_kb,
        "memory_drift_pct": round(drift_pct, 2),
    }
