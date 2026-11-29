import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from core.readiness.lifecycle import (
    SoakRecorder,
    compose_command,
    contains_approval_bypass,
    contains_secret,
    run_command,
)


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ok", "services": {"Core API": "operational"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


def _serve():
    server = HTTPServer(("127.0.0.1", 0), _HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_recorder_is_restart_safe_and_deduplicates(tmp_path):
    path = tmp_path / "soak.jsonl"
    first = SoakRecorder(path)
    assert first.append("cycle", {"cycle": 1}, event_id="cycle:1") is True
    second = SoakRecorder(path)
    assert second.append("cycle", {"cycle": 1}, event_id="cycle:1") is False
    assert second.append("restart", {"pid": 2}, event_id="restart:1") is True
    summary = second.summarize()
    assert summary["total_events"] == 2
    assert summary["duplicate_event_ids"] == 0
    assert summary["restarts"] == 1
    assert summary["status"] == "PASS"


def test_recorder_detects_secret_leaks_and_approval_bypass(tmp_path):
    path = tmp_path / "soak.jsonl"
    recorder = SoakRecorder(path)
    recorder.append("cycle", {"password": "plaintext-value"}, event_id="leak")
    recorder.append("cycle", {"approval_bypass": True}, event_id="bypass")
    summary = recorder.summarize()
    assert summary["secret_leaks"] == 1
    assert summary["approval_bypass_events"] == 1
    assert summary["status"] == "FAIL"
    assert contains_secret({"token": "abc123"})
    assert not contains_secret({"status": "ok"})
    assert contains_approval_bypass({"skip_approval": True})


def test_soak_runner_writes_summary(tmp_path, monkeypatch):
    import scripts.step10_lifecycle as lifecycle

    server = _serve()
    port = server.server_address[1]
    state = tmp_path / "soak.jsonl"
    summary_path = tmp_path / "summary.json"
    monkeypatch.setattr(
        lifecycle,
        "http_json",
        lambda url: {"ok": True, "status_code": 200, "latency_ms": 1.0, "body": {"status": "ok"}},
    )
    args = type(
        "Args",
        (),
        {
            "state": str(state),
            "summary": str(summary_path),
            "restart": False,
            "duration_hours": 0.00001,
            "interval_seconds": 0.01,
            "health_url": f"http://127.0.0.1:{port}/readyz",
        },
    )()
    assert lifecycle._run_soak(args) == 0
    data = json.loads(summary_path.read_text())
    assert data["status"] == "PASS"
    assert data["total_events"] >= 1
    server.shutdown()


def test_compose_command_and_fail_closed(tmp_path):
    cmd = compose_command(Path("docker/docker-compose.integration.yml"), "up", extra_args=["-d"])
    assert cmd[:3] == ["docker", "compose", "-p"]
    assert cmd[-1] == "-d"
    result = run_command(["definitely-not-a-real-command"], tmp_path)
    assert result["status"] == "BLOCKED"
