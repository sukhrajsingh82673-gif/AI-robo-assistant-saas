"""
ZONATA / URA Universal Linux Terminal Execution Fabric — Execution Gateway
Executes structured CommandPlans via runtime adapters under multi-level KillSwitch supervision,
process tree tracking, pre/post SHA-256 filesystem snapshots, and automated rollback backups.
"""

from typing import Dict, List, Optional, Any, Tuple
import os
import sys
import time
import uuid
import shutil
import hashlib
import json
import logging
import signal

from .models import (
    CommandPlan, TerminalSession, TerminalCommandRisk, SemanticExecutionState,
    FileSnapshot, ProcessInfo, TerminalStatus
)
from .security_gateway import TerminalSecurityGateway
from .runtime_adapters import BaseRuntimeAdapter

logger = logging.getLogger("zonata.terminal.gateway")

class TerminalExecutionGateway:
    """
    Governed Execution Gateway.
    Passes CommandPlans through runtime adapters, tracking process trees,
    capturing stdout/stderr, and maintaining immutable snapshot rollbacks.
    """

    def __init__(self, workspace_root: Optional[str] = None):
        import tempfile
        self.workspace_root = os.path.realpath(workspace_root or os.getcwd())
        # Keep backups strictly OUTSIDE workspace_root in a private 0o700 dir.
        self.backup_dir = tempfile.mkdtemp(prefix="zonata_terminal_backups_")
        os.chmod(self.backup_dir, 0o700)
        self._active_processes: Dict[int, Dict[str, Any]] = {}
        self._snapshots: Dict[str, FileSnapshot] = {}

    def execute_plan(
        self,
        session: TerminalSession,
        plan: CommandPlan,
        adapter: BaseRuntimeAdapter
    ) -> Dict[str, Any]:
        """
        Executes a planned command through the chosen adapter with full governance.
        """
        start_time = time.time()
        session.status = TerminalStatus.EXECUTING
        session.current_command = plan.command
        session.current_plan = plan

        # 1. Check KillSwitch barrier before starting
        from ..killswitch_matrix import KillSwitchMatrix, KillSwitchEngagedException
        try:
            ks = KillSwitchMatrix(tenant_id=session.tenant_id)
            ks.assert_can_execute(
                company_id=session.company_id,
                session_id=session.session_id,
                agent_id=session.agent_id
            )
        except KillSwitchEngagedException as e:
            session.status = TerminalStatus.STOPPED
            session.log(f"Execution halted by KillSwitch barrier: {str(e)}")
            return {
                "status": "STOPPED",
                "semantic_state": SemanticExecutionState.COMMAND_EXECUTED.value,
                "error": f"Halted by KillSwitch barrier: {str(e)}",
                "exit_code": 130,
                "verified": False,
                "duration_ms": (time.time() - start_time) * 1000
            }


        # 2. Check forbidden patterns
        is_safe, sec_err = TerminalSecurityGateway.check_forbidden(plan.command)
        if not is_safe:
            session.status = TerminalStatus.FAILED
            session.log(f"Security Alert: {sec_err}")
            return {
                "status": "POLICY_DENIED",
                "semantic_state": SemanticExecutionState.COMMAND_EXECUTED.value,
                "error": sec_err,
                "exit_code": 126,
                "verified": False,
                "duration_ms": (time.time() - start_time) * 1000
            }

        # 3. Path boundary verification
        is_safe_path, safe_cwd = TerminalSecurityGateway.verify_workspace_boundary(
            plan.working_directory, session.workspace
        )
        if not is_safe_path:
            session.status = TerminalStatus.FAILED
            return {
                "status": "POLICY_DENIED",
                "error": f"Working directory '{plan.working_directory}' exceeds workspace boundary.",
                "exit_code": 126,
                "verified": False,
                "duration_ms": (time.time() - start_time) * 1000
            }

        # 4. Scrub command of raw credentials before execution
        scrubbed_cmd = TerminalSecurityGateway.scrub_credentials(plan.command)
        session.log(f"Executing: {scrubbed_cmd}")

        # 5. Execute via runtime adapter wrapped in ActionGateway (snapshot taken INSIDE authorized callback!)
        from core.action_envelope import ActionEnvelope
        from core.action_gateway import ActionGatewayRejection, action_gateway
        _rl_val = getattr(getattr(plan, "risk_level", None), "value", str(getattr(plan, "risk_level", "MEDIUM") or "MEDIUM")).upper()
        _risk_cls = "HIGH" if _rl_val in ("HIGH", "CRITICAL", "DESTRUCTIVE", "FINANCIAL_ACTION", "DATA_DELETION", "PRODUCTION_MUTATION", "CREDENTIAL_ACCESS") else "MEDIUM"
        _act_cls = "DELETE_DATA" if (plan.filesystem_impact == "DESTRUCTIVE" or _rl_val == "DATA_DELETION") else "EXTERNAL_API_WRITE"
        _now = time.time()
        _env = ActionEnvelope(
            action_id=f"act_uterm_{plan.plan_id[:12]}",
            tenant_id=session.tenant_id,
            company_id=session.company_id or "",
            mission_id=session.session_id,
            workflow_id="universal_terminal",
            agent_id=session.agent_id,
            parent_agent_id=None,
            capability_id="terminal.execute",
            target=f"terminal:{safe_cwd}",
            intent=scrubbed_cmd[:120],
            parameters_hash="",
            risk_class=_risk_cls,
            authorization_contract_id=getattr(plan, "grant_id", None),
            approval_id=getattr(plan, "approval_id", None),
            credential_handle=None,
            idempotency_key=f"uterm-{plan.plan_id}",
            deadline=_now + float(plan.timeout_sec or 30),
            parent_action_id=None,
            causality_id=session.session_id,
            created_at=_now,
            expires_at=_now + float(plan.timeout_sec or 30),
            parameters={"command": scrubbed_cmd, "cwd": safe_cwd},
            action_class=_act_cls,
            principal_type="AGENT",
            principal_id=session.agent_id,
        )
        snapshot = None

        def _authorized_run():
            nonlocal snapshot
            if plan.filesystem_impact in ["LOCAL", "SYSTEM", "DESTRUCTIVE"] and plan.rollback_strategy == "SNAPSHOT_RESTORE":
                snapshot = self.create_snapshot(session, safe_cwd)
            return adapter.execute_command(
                session_id=session.session_id,
                command=plan.command,
                cwd=safe_cwd,
                timeout_sec=plan.timeout_sec,
            )

        try:
            adapter_res = action_gateway.execute_governed_operation(_env, _authorized_run)
        except ActionGatewayRejection as rej:
            session.status = TerminalStatus.STOPPED if "KILL_SWITCH" in rej.rule else TerminalStatus.FAILED
            session.log(f"Execution rejected by ActionGateway: {rej}")
            return {
                "status": "POLICY_DENIED",
                "semantic_state": SemanticExecutionState.COMMAND_EXECUTED.value,
                "error": str(rej),
                "rule": rej.rule,
                "exit_code": 126,
                "verified": False,
                "duration_ms": (time.time() - start_time) * 1000,
            }

        exit_code = adapter_res["exit_code"]
        raw_stdout = adapter_res.get("stdout", "")
        raw_stderr = adapter_res.get("stderr", "")

        # 7. Post-process output: prompt injection neutralization and credential scrubbing
        clean_stdout, injection_stdout = TerminalSecurityGateway.sanitize_untrusted_output(raw_stdout)
        clean_stderr, injection_stderr = TerminalSecurityGateway.sanitize_untrusted_output(raw_stderr)
        scrubbed_stdout = TerminalSecurityGateway.scrub_credentials(clean_stdout)
        scrubbed_stderr = TerminalSecurityGateway.scrub_credentials(clean_stderr)

        if injection_stdout or injection_stderr:
            session.log("WARNING: Prompt injection payload detected in output and neutralized into safe data.")

        # 8. Determine semantic execution state
        # INVARIANT: exit code 0 != task success
        semantic_state = SemanticExecutionState.COMMAND_EXECUTED
        if exit_code == 0:
            semantic_state = SemanticExecutionState.COMMAND_SUCCEEDED

        duration_ms = adapter_res.get("duration_ms", (time.time() - start_time) * 1000)

        # Evidence package hash
        evidence_payload = {
            "session_id": session.session_id,
            "plan_id": plan.plan_id,
            "command": scrubbed_cmd,
            "cwd": safe_cwd,
            "exit_code": exit_code,
            "stdout_sha256": hashlib.sha256(scrubbed_stdout.encode()).hexdigest(),
            "stderr_sha256": hashlib.sha256(scrubbed_stderr.encode()).hexdigest(),
            "snapshot_id": snapshot.snapshot_id if snapshot else None,
            "timestamp": time.time()
        }
        evidence_id = hashlib.sha256(json.dumps(evidence_payload, sort_keys=True).encode()).hexdigest()
        session.evidence_ids.append(evidence_id)

        session.log(f"Completed command (exit: {exit_code}, state: {semantic_state.value}, evidence: {evidence_id[:8]})")

        return {
            "status": "SUCCEEDED" if exit_code == 0 else "FAILED",
            "semantic_state": semantic_state.value,
            "exit_code": exit_code,
            "stdout": scrubbed_stdout,
            "stderr": scrubbed_stderr,
            "evidence_id": evidence_id,
            "snapshot_id": snapshot.snapshot_id if snapshot else None,
            "timed_out": adapter_res.get("timed_out", False),
            "duration_ms": duration_ms
        }

    def create_snapshot(self, session: TerminalSession, target_path: str) -> FileSnapshot:
        """Creates pre-execution snapshot (supports both files and directories) for rollback safety."""
        snap_id = f"snap_{uuid.uuid4().hex[:8]}"
        pre_sha = None
        backup_path = None
        if os.path.islink(target_path):
            raise PermissionError(f"Refusing to snapshot symlink target: {target_path}")
        real_target = os.path.realpath(target_path)
        if os.path.commonpath([real_target, os.path.realpath(session.workspace)]) != os.path.realpath(session.workspace):
            raise PermissionError(f"Snapshot target escapes session workspace: {target_path}")

        if os.path.exists(real_target):
            if os.path.isfile(real_target):
                with open(real_target, "rb") as f:
                    pre_sha = hashlib.sha256(f.read()).hexdigest()
                backup_path = os.path.join(self.backup_dir, f"{os.path.basename(real_target)}.{snap_id}.bak")
                shutil.copy2(real_target, backup_path)
            elif os.path.isdir(real_target):
                h = hashlib.sha256()
                for root, dirs, files in os.walk(real_target, followlinks=False):
                    dirs.sort()
                    for fname in sorted(files):
                        fp = os.path.join(root, fname)
                        if os.path.islink(fp):
                            continue
                        rel = os.path.relpath(fp, real_target)
                        h.update(rel.encode("utf-8"))
                        try:
                            with open(fp, "rb") as f:
                                h.update(f.read())
                        except Exception:
                            pass
                pre_sha = h.hexdigest()
                backup_path = os.path.join(self.backup_dir, f"dir_{os.path.basename(real_target)}_{snap_id}")
                shutil.copytree(real_target, backup_path, symlinks=True)

        snapshot = FileSnapshot(
            snapshot_id=snap_id,
            target_path=real_target,
            pre_sha256=pre_sha,
            backup_path=backup_path
        )
        self._snapshots[snap_id] = snapshot
        session.snapshots[snap_id] = snapshot
        return snapshot

    def rollback(self, snapshot_id: str) -> bool:
        """Rolls back file or directory mutations from a previous snapshot (rejects symlinks)."""
        snap = self._snapshots.get(snapshot_id)
        if not snap or os.path.islink(snap.target_path):
            return False

        if snap.backup_path and os.path.exists(snap.backup_path):
            if os.path.isdir(snap.backup_path):
                if os.path.exists(snap.target_path):
                    shutil.rmtree(snap.target_path)
                shutil.copytree(snap.backup_path, snap.target_path, symlinks=True)
                return True
            shutil.copy2(snap.backup_path, snap.target_path)
            return True
        elif snap.pre_sha256 is None and os.path.exists(snap.target_path):
            if os.path.isdir(snap.target_path):
                shutil.rmtree(snap.target_path)
            else:
                os.remove(snap.target_path)
            return True
        return False

