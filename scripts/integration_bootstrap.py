#!/usr/bin/env python3
"""Integration Environment Validator & Multi-Tenant All-Flags-On Bootstrapper."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.status.probe import ServiceStatus, StatusProbeEngine


def _run_status_probe(once: bool = False) -> int:
    export_path = pathlib.Path(os.environ.get("STATUS_EXPORT_PATH", "/srv/status/status.json"))
    target_url = os.environ.get("TARGET_GATEWAY_URL", "http://127.0.0.1:8080/readyz")
    interval = max(1, int(os.environ.get("STATUS_PROBE_INTERVAL_SECONDS", "15")))
    engine = StatusProbeEngine()

    while True:
        gateway_up = False
        try:
            with urllib.request.urlopen(target_url, timeout=3) as resp:
                gateway_up = 200 <= getattr(resp, "status", 0) < 400
        except (urllib.error.URLError, OSError):
            gateway_up = False
        engine.update_service_status(
            "Core API",
            ServiceStatus.OPERATIONAL if gateway_up else ServiceStatus.DEGRADED,
        )
        payload = engine.export_status_json()
        export_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = export_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        tmp_path.replace(export_path)
        if once:
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0
        time.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 10B Integration Environment Bootstrap")
    parser.add_argument(
        "--role",
        default="bootstrap",
        choices=["bootstrap", "host-harness", "status-probe"],
    )
    parser.add_argument("--once", action="store_true", help="Exit after single status-probe write")
    args = parser.parse_args()

    if args.role == "status-probe":
        return _run_status_probe(once=args.once)

    from core.readiness.integration_env import (
        bootstrap_integration_tenants,
        validate_integration_compose,
    )

    compose_status = validate_integration_compose(REPO_ROOT)
    boot_status = bootstrap_integration_tenants()
    out = {"role": args.role, "compose": compose_status, "bootstrap": boot_status}
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0 if compose_status["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
