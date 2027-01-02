"""Regression & attack tests for Step 6 PR 3: sandbox, terminal, verification & ActionGateway hardening (LOCAL)."""

from __future__ import annotations

import pathlib
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_vm_and_remote_adapters_fail_closed_not_implemented(monkeypatch):
    """VMRuntimeAdapter and RemoteLinuxRuntimeAdapter must NEVER execute on local host even with URL/env flags."""
    from core.universal_terminal.runtime_adapters import RemoteLinuxRuntimeAdapter, VMRuntimeAdapter

    monkeypatch.setenv("REMOTE_LINUX_NODE_URL", "http://example.invalid")
    monkeypatch.setenv("ZONATA_ALLOW_HOST_SHELL", "1")
    with patch("subprocess.run") as m_sub:
        vm = VMRuntimeAdapter()
        r_vm = vm.execute_command("s1", "echo pwned", "/tmp")
        assert r_vm["exit_code"] == 126 and r_vm.get("status") == "NOT_IMPLEMENTED"
        assert m_sub.call_count == 0

        rem = RemoteLinuxRuntimeAdapter()
        r_rem = rem.execute_command("s2", "echo pwned", "/tmp")
        assert r_rem["exit_code"] == 126 and r_rem.get("status") == "NOT_IMPLEMENTED"
        assert m_sub.call_count == 0


def test_container_adapter_uses_argv_network_none_and_scrubbed_env(monkeypatch):
    """ContainerRuntimeAdapter must NOT use shell=True, deny network, scrub secrets, and block PATH hijack."""
    from core.universal_terminal.runtime_adapters import ContainerRuntimeAdapter

    monkeypatch.setenv("SUPER_SECRET_TOKEN", "do_not_leak_to_sandbox")
    monkeypatch.setenv("APP_ENV", "production")
    adapter = ContainerRuntimeAdapter()
    fake_proc = MagicMock(returncode=0, stdout="ok", stderr="")
    with patch.object(adapter, "_detect_engine", return_value="docker"), \
         patch("shutil.which", return_value="/usr/bin/docker"), \
         patch("subprocess.run", return_value=fake_proc) as m_run:
        res = adapter.execute_command("s1", "echo hi; uname -a", "/tmp", env={"PATH": "/tmp/evil"})
    assert res["exit_code"] == 0
    args, kwargs = m_run.call_args
    assert kwargs["shell"] is False
    argv = args[0]
    assert argv[0] == "/usr/bin/docker"
    assert "--network=none" in argv
    assert "--read-only" in argv
    assert "--cap-drop=ALL" in argv
    assert "SUPER_SECRET_TOKEN" not in kwargs["env"]
    assert "/tmp/evil" not in kwargs["env"]["PATH"]


def test_verification_layer_blocks_eval_rce():
    """DeterministicCodeVerificationLayer must safely evaluate assertions and reject RCE/DoS payloads."""
    from core.verification.layers import _safe_eval_assertion

    assert _safe_eval_assertion("data['score'] >= 90 and len(data['pages']) == 2", {"data": {"score": 95, "pages": ["a", "b"]}}) is True
    assert _safe_eval_assertion("data.get('status') == 'OK'", {"data": {"status": "FAIL"}}) is False
    for rce in (
        "__import__('os').system('id')",
        "().__class__.__bases__[0].__subclasses__()",
        "open('/etc/passwd').read()",
        "[x for x in (1,2)]",
        "('a' * 1000) * 1000",
        "'%9999999s' % 1",
    ):
        with pytest.raises((ValueError, SyntaxError)):
            _safe_eval_assertion(rce, {"data": {}})


def test_terminal_verification_blocks_ssrf_and_uses_shell_false():
    """TerminalVerificationEngine must block metadata SSRF via pinned_http_request and never call shell=True."""
    from core.universal_terminal.models import VerificationPostcondition
    from core.universal_terminal.verification_engine import TerminalVerificationEngine

    tve = TerminalVerificationEngine()
    ok_meta, code_meta, _ = tve._evaluate_condition(
        VerificationPostcondition(name="ssrf", check_type="HEALTH_URL_OK", expected_value="http://169.254.169.254/latest/meta-data/")
    )
    assert ok_meta is False and code_meta == "SSRF_BLOCKED"

    ok_file, code_file, _ = tve._evaluate_condition(
        VerificationPostcondition(name="file", check_type="HEALTH_URL_OK", expected_value="file:///etc/passwd")
    )
    assert ok_file is False and code_file == "BLOCKED_SCHEME"

    with patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="ok", stderr="")) as m_run:
        ok_cmd, _, _ = tve._evaluate_condition(
            VerificationPostcondition(name="cmd", check_type="COMMAND_OUTPUT_MATCH", expected_value=("echo ok", "ok"))
        )
    assert ok_cmd is True and m_run.call_args.kwargs["shell"] is False


def test_coworker_policy_evaluator_checks_forbidden_before_risk_and_enforces_low_ceiling():
    """Explicitly forbidden CRITICAL action must be denied (case-insensitive); declared risk_level honored."""
    from core.coworker.contracts import CapabilityCategory, CapabilityDefinition, CoworkerProfile, RiskLevel
    from core.coworker.policy_evaluator import CoworkerPolicyEvaluator

    pe = CoworkerPolicyEvaluator(tenant_id="tnt_pe")
    worker = CoworkerProfile(
        worker_id="w1", tenant_id="tnt_pe", role="OPS", department="ops",
        skills=[], capabilities=[], credential_scope=[], platform_scope=[], allowed_providers=[],
        risk_limit=RiskLevel.LOW, status="ACTIVE",
        authority_scope={"forbidden_actions": ["finance.wire_transfer"]},
    )
    cap_forb = CapabilityDefinition(
        capability_id="FINANCE.WIRE_TRANSFER", name="Wire", category=CapabilityCategory.API,
        description="wire", providers=["p1"], preferred_provider="p1",
        risk_level=RiskLevel.CRITICAL, requires_human_approval=True,
    )
    allowed, req_appr, _, reason = pe.evaluate_request(worker, cap_forb, {"amount": 99999})
    assert allowed is False and req_appr is False and "forbidden" in (reason or "").lower()

    cap_med = CapabilityDefinition(
        capability_id="terminal.file_operation", name="File", category=CapabilityCategory.TERMINAL,
        description="file", providers=["p1"], preferred_provider="p1",
        risk_level=RiskLevel.MEDIUM, requires_human_approval=False,
    )
    allowed2, req_appr2, _, _ = pe.evaluate_request(worker, cap_med, {})
    assert allowed2 is True and req_appr2 is True


def test_fallback_manager_denial_is_final_and_requires_fresh_auth():
    """FallbackManager must STOP on final denial and require fresh_auth_approved before switching methods."""
    from core.coworker.contracts import ExecutionResult
    from core.coworker.fallback_manager import FallbackManager

    reg = MagicMock()
    fb_prov = MagicMock()
    reg.get_provider.return_value = fb_prov
    fm = FallbackManager(reg)

    prim = MagicMock()
    prim.providerId.return_value = "api_primary"
    prim.execute.return_value = ExecutionResult(
        provider_id="api_primary", capability_id="c1", execution_id="e1",
        status="POLICY_DENIED", error_message="owner denied",
    )
    res, trace = fm.execute_with_fallback("c1", {}, {}, prim, ["browser_fb"])
    assert res.status == "POLICY_DENIED"
    assert fb_prov.execute.call_count == 0
    assert any("final denial" in t for t in trace)

    # Non-denial failure without fresh_auth_approved must NOT invoke fallback on mutating action
    prim.execute.return_value = ExecutionResult(
        provider_id="api_primary", capability_id="c1", execution_id="e2",
        status="FAILED", error_message="timeout",
    )
    res2, trace2 = fm.execute_with_fallback("c1", {}, {}, prim, ["browser_fb"])
    assert fb_prov.execute.call_count == 0
    assert any("fresh authorization required" in t for t in trace2)


def test_evidence_ledger_adapter_never_swallows_write_failures():
    """EvidenceLedgerAdapter must propagate ledger append errors instead of returning a fake digest."""
    from core.coworker.contracts import ExecutionResult, TaskNode, VerificationResult, VerificationStatus
    from core.coworker.evidence_ledger_adapter import EvidenceLedgerAdapter

    ledger = MagicMock()
    ledger.seal_evidence.side_effect = RuntimeError("disk full")
    adapter = EvidenceLedgerAdapter(tenant_id="tnt_ev", ledger=ledger)
    task = TaskNode(task_id="t1", mission_id="m1", title="T", capability_id="c1")
    res = ExecutionResult(provider_id="p1", capability_id="c1", execution_id="e1", status="SUCCESS")
    ver = VerificationResult(status=VerificationStatus.VERIFIED, verified_by="checker", independent=True, confidence=1.0, evidence_details={})
    with pytest.raises(RuntimeError, match="disk full"):
        adapter.record_coworker_action("m1", task, res, ver, "auth_1")


def test_mcp_server_rejects_missing_tenant_and_host_agent_blocks_reset_in_prod(monkeypatch):
    """SandboxedMCPServer rejects missing identity; HostAgent blocks reset_kill_switch_for_test in prod."""
    from core.host.agent import ZonataHostAgent
    from core.mcp.server import SandboxedMCPServer

    srv = SandboxedMCPServer()
    resp = srv._handle_tools_call(1, {"name": "calculator", "arguments": {}})
    assert "error" in resp and "mandatory" in resp["error"]["message"]

    monkeypatch.setenv("APP_ENV", "production")
    agent = ZonataHostAgent(tenant_id="tnt_h", company_id="cmp_h", device_id="dev_1")
    with pytest.raises(PermissionError):
        agent.reset_kill_switch_for_test()


def test_terminal_directory_snapshot_and_rollback():
    """TerminalExecutionGateway snapshots and rolls back full directories cleanly."""
    from core.universal_terminal.execution_gateway import TerminalExecutionGateway
    from core.universal_terminal.models import TerminalSession

    with tempfile.TemporaryDirectory() as td:
        ws = pathlib.Path(td) / "site"
        ws.mkdir()
        idx = ws / "index.html"
        idx.write_text("<h1>Original</h1>", encoding="utf-8")
        gw = TerminalExecutionGateway(workspace_root=td)
        sess = TerminalSession(
            session_id="s_dir", tenant_id="t1", company_id="c1",
            mission_id="m1", task_id="tsk1", agent_id="a1",
            environment_id="env1", runtime_id="rt1",
            authorization_context={}, risk_level="LOW",
            workspace=str(ws), network_policy="DENY", credential_scope=[],
        )
        snap = gw.create_snapshot(sess, str(ws))
        assert snap.backup_path and pathlib.Path(snap.backup_path).is_dir()
        idx.write_text("<h1>Broken</h1>", encoding="utf-8")
        (ws / "junk.txt").write_text("oops", encoding="utf-8")
        assert gw.rollback(snap.snapshot_id) is True
        assert idx.read_text(encoding="utf-8") == "<h1>Original</h1>"
        assert not (ws / "junk.txt").exists()


def test_round2_verification_tuple_env_and_terminal_provider_hardening(monkeypatch):
    """Round-2 regressions: 3-tuple pinned_http_request, scrubbed env, python3 -u -c, rollback boundary, disallowed sw."""
    from core.coworker.providers.terminal_provider import TerminalProvider
    from core.universal_terminal.models import VerificationPostcondition
    from core.universal_terminal.verification_engine import TerminalVerificationEngine

    tve = TerminalVerificationEngine()
    with patch("core.net_safety.pinned_http_request", return_value=(200, {}, b"ok")):
        ok_http, code_http, _ = tve._evaluate_condition(
            VerificationPostcondition(name="ok", check_type="HEALTH_URL_OK", expected_value="http://127.0.0.1:8080/healthz")
        )
    assert ok_http is True and code_http == 200

    monkeypatch.setenv("TOP_SECRET_VERIFY_ENV", "must_not_leak")
    with patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="pytest ok", stderr="")) as m_run:
        ok_ps, _, _ = tve._evaluate_condition(
            VerificationPostcondition(name="ps", check_type="PROCESS_RUNNING", expected_value="pytest")
        )
        ok_nf, _, _ = tve._evaluate_condition(
            VerificationPostcondition(name="nf", check_type="NO_FAILING_TESTS", expected_value=("echo ok",))
        )
    assert ok_ps is True and ok_nf is True
    for call in m_run.call_args_list:
        assert "env" in call.kwargs and "TOP_SECRET_VERIFY_ENV" not in call.kwargs["env"]

    with tempfile.TemporaryDirectory() as td:
        tp = TerminalProvider(workspace_root=td)
        assert tp._backup_dir and not tp._backup_dir.startswith(td)

        # Inline python bypass variants blocked (including value-taking flags before -c/-m)
        for bad_args in (["-u", "-c", "print(1)"], ["-cprint(1)"], ["-m", "http.server"], ["-W", "ignore", "-c", "print(123)"], ["-X", "dev", "-m", "http.server"]):
            r = tp.execute("terminal.invoke_tool", {"tool_name": "python3", "arguments": bad_args}, {"tenant_id": "t1"})
            assert r.status == "POLICY_DENIED", bad_args

        # Unconstrained git removed from invoke_tool; inspect_git blocks --output
        r_git = tp.execute("terminal.invoke_tool", {"tool_name": "git", "arguments": ["-c", "alias.x=!id", "x"]}, {"tenant_id": "t1"})
        assert r_git.status == "POLICY_DENIED"
        r_ig = tp.execute("terminal.inspect_git", {"subcommand": "diff --output=/tmp/pwn", "repo_path": "."}, {})
        assert r_ig.status == "POLICY_DENIED"

        # Workspace boundary enforced for read binaries in invoke_tool
        with tempfile.TemporaryDirectory() as outside_dir:
            outside_f = pathlib.Path(outside_dir) / "secret_note.txt"
            outside_f.write_text("no", encoding="utf-8")
            r_cat = tp.execute("terminal.invoke_tool", {"tool_name": "cat", "arguments": [str(outside_f)]}, {"tenant_id": "t1"})
            assert r_cat.status == "POLICY_DENIED"

        # Disallowed binary in inspect_software
        r_sw = tp.execute("terminal.inspect_software", {"tools": ["evil_bin"]}, {})
        assert r_sw.output["software"]["evil_bin"]["version"] == "DISALLOWED_BINARY"

        # Rollback rejects arbitrary backup_path outside managed backup dir
        outside = pathlib.Path(td) / "attacker_backup.txt"
        outside.write_text("pwned", encoding="utf-8")
        target = pathlib.Path(td) / "target.txt"
        target.write_text("safe", encoding="utf-8")
        r_rb = tp.execute("terminal.rollback", {"backup_path": str(outside), "file_path": str(target)}, {})
        assert r_rb.status == "POLICY_DENIED"
        assert target.read_text(encoding="utf-8") == "safe"
