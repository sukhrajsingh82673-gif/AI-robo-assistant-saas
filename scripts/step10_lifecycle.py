#!/usr/bin/env python3
"""Step 10C: integration lifecycle, health probes, and restart-safe soak runs."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import resource
import sys
import time
from typing import Any, Dict

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.readiness.lifecycle import (  # noqa: E402
    SoakRecorder,
    compose_command,
    http_json,
    run_command,
    utc_now,
    wait_for_http,
)


def _compose_paths(args: argparse.Namespace):
    main = pathlib.Path(args.compose)
    status = pathlib.Path(args.status_compose)
    if not main.is_absolute():
        main = REPO_ROOT / main
    if not status.is_absolute():
        status = REPO_ROOT / status
    return main, status


def _run_lifecycle_action(args: argparse.Namespace, action: str) -> int:
    main, status = _compose_paths(args)
    if not main.exists():
        print(json.dumps({"status": "BLOCKED", "error": f"missing {main}"}))
        return 2
    if not status.exists():
        print(json.dumps({"status": "BLOCKED", "error": f"missing {status}"}))
        return 2

    if action == "reset":
        down = run_command(
            compose_command(
                main,
                "down",
                project_name=args.project,
                extra_args=["-v"] if args.volumes else [],
            ),
            REPO_ROOT,
            timeout_seconds=args.timeout,
        )
        if down["status"] not in ("PASS",):
            print(json.dumps({"status": "FAIL", "phase": "down", "result": down}, indent=2))
            return 1
        action = "up"

    extra = ["-v"] if action == "down" and args.volumes else []
    if action == "up":
        extra.append("-d")
    result = run_command(
        compose_command(main, action, project_name=args.project, extra_args=extra),
        REPO_ROOT,
        timeout_seconds=args.timeout,
    )
    payload: Dict[str, Any] = {"status": result["status"], "phase": action, "result": result}
    if action == "up" and result["status"] == "PASS":
        health = wait_for_http(args.health_url, timeout_seconds=args.wait_timeout)
        payload["health"] = health
        if not health.get("ok"):
            payload["status"] = "FAIL"
        status_up = run_command(
            compose_command(status, "up", project_name=f"{args.project}_status", extra_args=["-d"]),
            REPO_ROOT,
            timeout_seconds=args.timeout,
        )
        payload["status_cell"] = status_up
        if status_up["status"] != "PASS":
            payload["status"] = "FAIL"
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if payload["status"] == "PASS" else 1


def _run_soak(args: argparse.Namespace) -> int:
    recorder = SoakRecorder(pathlib.Path(args.state))
    if args.restart:
        recorder.append("restart", {"pid": os.getpid(), "at": utc_now()})

    duration_seconds = max(0.0, float(args.duration_hours) * 3600.0)
    interval = max(0.0, float(args.interval_seconds))
    started = time.time()
    cycles = 0
    errors = 0
    while True:
        elapsed = time.time() - started
        if elapsed >= duration_seconds:
            break
        cycles += 1
        cycle_id = f"cycle:{int(started)}:{cycles}"
        health = http_json(args.health_url)
        payload = {
            "cycle": cycles,
            "elapsed_seconds": round(elapsed, 3),
            "health": health,
            "max_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        if health.get("ok"):
            recorder.append("cycle", payload, event_id=cycle_id)
        else:
            errors += 1
            recorder.append("cycle_error", payload, event_id=cycle_id)
        if interval:
            time.sleep(interval)

    summary = recorder.summarize()
    summary.update(
        {
            "requested_duration_seconds": duration_seconds,
            "observed_duration_seconds": round(time.time() - started, 3),
            "cycles_requested": cycles,
            "errors_observed": errors,
            "restart_safe": summary["duplicate_event_ids"] == 0,
            "evaluated_at": utc_now(),
        }
    )
    if summary["status"] == "PASS" and errors == 0:
        summary["status"] = "PASS"
    else:
        summary["status"] = "FAIL"

    out = pathlib.Path(args.summary)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 1


def _run_health(args: argparse.Namespace) -> int:
    payload = {
        "api": http_json(args.health_url),
        "status_cell": http_json(args.status_url),
        "evaluated_at": utc_now(),
    }
    payload["status"] = "PASS" if payload["api"].get("ok") and payload["status_cell"].get("ok") else "FAIL"
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if payload["status"] == "PASS" else 1


def _run_status(args: argparse.Namespace) -> int:
    summary = SoakRecorder(pathlib.Path(args.state)).summarize()
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Step 10C integration lifecycle and soak")
    parser.add_argument("action", choices=["up", "down", "reset", "health", "soak", "status"])
    parser.add_argument("--compose", default="docker/docker-compose.integration.yml")
    parser.add_argument("--status-compose", default="docker/status/docker-compose.status-cell.yml")
    parser.add_argument("--project", default="zonata_step10")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--wait-timeout", type=int, default=240)
    parser.add_argument("--health-url", default="http://127.0.0.1:8080/readyz")
    parser.add_argument("--status-url", default="http://127.0.0.1:8090/status.json")
    parser.add_argument("--state", default="docs/operations/step10c-soak.jsonl")
    parser.add_argument("--summary", default="docs/operations/step10c-soak.json")
    parser.add_argument("--duration-hours", type=float, default=0.001)
    parser.add_argument("--interval-seconds", type=float, default=1.0)
    parser.add_argument("--restart", action="store_true")
    parser.add_argument(
        "--volumes",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Remove named volumes on down/reset (use --no-volumes to keep them)",
    )
    args = parser.parse_args()

    if args.action in ("up", "down", "reset"):
        return _run_lifecycle_action(args, args.action)
    if args.action == "health":
        return _run_health(args)
    if args.action == "soak":
        return _run_soak(args)
    return _run_status(args)


if __name__ == "__main__":
    raise SystemExit(main())
