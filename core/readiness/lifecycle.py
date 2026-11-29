"""Step 10C lifecycle, restart-safe soak recording, and drill helpers."""

from __future__ import annotations

import datetime
import fcntl
import json
import os
import pathlib
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

SCHEMA_VERSION = "step10c.soak.v1"
SECRET_PATTERNS = (
    re.compile(r"(?i)(password|secret|api[_-]?key|token|master[_-]?key)[\"']?\s*[:=]\s*[\"']?[^\s,}]+"),
    re.compile(r"postgres(?:ql)?://[^:\s]+:[^@\s]+@"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
APPROVAL_BYPASS_MARKERS = ("approval_bypass", "bypass_approval", "skip_approval")


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _json_text(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def contains_secret(value: Any) -> bool:
    text = _json_text(value)
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def contains_approval_bypass(value: Any) -> bool:
    text = _json_text(value).lower()
    return any(marker in text for marker in APPROVAL_BYPASS_MARKERS)


class SoakRecorder:
    """Append-only JSONL recorder that survives process restarts.

    Event IDs are the idempotency key. Replaying an event after a restart is a
    no-op, which is what makes the soak summary safe to resume.
    """

    def __init__(self, path: pathlib.Path):
        self.path = pathlib.Path(path)

    def _existing_ids(self, handle) -> set[str]:
        handle.seek(0)
        ids: set[str] = set()
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            event_id = record.get("event_id")
            if event_id:
                ids.add(str(event_id))
        return ids

    def append(
        self,
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
        event_id: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> bool:
        record = {
            "schema_version": SCHEMA_VERSION,
            "event_id": event_id or f"{event_type}:{time.time_ns()}",
            "event_type": event_type,
            "timestamp": timestamp or utc_now(),
            "payload": payload or {},
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                if str(record["event_id"]) in self._existing_ids(handle):
                    return False
                handle.seek(0, os.SEEK_END)
                handle.write(json.dumps(record, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
                return True
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def events(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out: List[Dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    out.append({"event_type": "corrupt_record", "raw": line})
        return out

    def summarize(self) -> Dict[str, Any]:
        events = self.events()
        ids = [str(e.get("event_id")) for e in events if e.get("event_id")]
        event_types: Dict[str, int] = {}
        errors: List[Dict[str, Any]] = []
        leaks = 0
        approval_bypasses = 0
        restarts = 0
        for event in events:
            event_type = str(event.get("event_type") or "unknown")
            event_types[event_type] = event_types.get(event_type, 0) + 1
            if event_type in ("error", "cycle_error"):
                errors.append(event)
            if event_type == "restart":
                restarts += 1
            if contains_secret(event.get("payload")):
                leaks += 1
            if contains_approval_bypass(event.get("payload")):
                approval_bypasses += 1
        return {
            "schema_version": SCHEMA_VERSION,
            "path": str(self.path),
            "total_events": len(events),
            "unique_event_ids": len(set(ids)),
            "duplicate_event_ids": len(ids) - len(set(ids)),
            "event_types": event_types,
            "errors": len(errors),
            "restarts": restarts,
            "secret_leaks": leaks,
            "approval_bypass_events": approval_bypasses,
            "first_timestamp": events[0].get("timestamp") if events else None,
            "last_timestamp": events[-1].get("timestamp") if events else None,
            "status": "PASS"
            if events
            and len(ids) == len(set(ids))
            and not errors
            and leaks == 0
            and approval_bypasses == 0
            else "FAIL",
        }


def compose_command(
    compose_file: pathlib.Path,
    action: str,
    services: Optional[Sequence[str]] = None,
    project_name: str = "zonata_step10",
    extra_args: Optional[Sequence[str]] = None,
) -> List[str]:
    cmd = [
        "docker",
        "compose",
        "-p",
        project_name,
        "-f",
        str(compose_file),
        action,
    ]
    if extra_args:
        cmd.extend(extra_args)
    if services:
        cmd.extend(services)
    return cmd


def run_command(
    cmd: Sequence[str],
    cwd: pathlib.Path,
    timeout_seconds: int = 300,
) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            list(cmd),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except FileNotFoundError as exc:
        return {
            "status": "BLOCKED",
            "returncode": None,
            "command": list(cmd),
            "stdout": "",
            "stderr": f"{type(exc).__name__}: {exc}",
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "status": "TIMEOUT",
            "returncode": None,
            "command": list(cmd),
            "stdout": exc.stdout or "",
            "stderr": exc.stderr or "",
        }
    return {
        "status": "PASS" if proc.returncode == 0 else "FAIL",
        "returncode": proc.returncode,
        "command": list(cmd),
        "stdout": proc.stdout[-8000:],
        "stderr": proc.stderr[-8000:],
    }


def http_json(url: str, timeout_seconds: float = 5.0) -> Dict[str, Any]:
    started = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
            body = response.read(200_000).decode("utf-8", errors="replace")
            status_code = getattr(response, "status", 0)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {
            "ok": False,
            "status_code": None,
            "latency_ms": round((time.time() - started) * 1000, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        parsed = {"raw": body[:2000]}
    return {
        "ok": 200 <= int(status_code) < 400,
        "status_code": status_code,
        "latency_ms": round((time.time() - started) * 1000, 2),
        "body": parsed,
    }


def wait_for_http(url: str, timeout_seconds: int = 180, interval_seconds: float = 2.0) -> Dict[str, Any]:
    deadline = time.time() + timeout_seconds
    last: Dict[str, Any] = {"ok": False, "error": "not attempted"}
    attempts = 0
    while time.time() < deadline:
        attempts += 1
        last = http_json(url)
        if last.get("ok"):
            last["attempts"] = attempts
            return last
        time.sleep(interval_seconds)
    last["attempts"] = attempts
    return last
