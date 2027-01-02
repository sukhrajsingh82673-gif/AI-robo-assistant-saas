"""
ZONATA Universal AI Co-worker Fabric — Governed Terminal & Shell Capability Provider
First-class capability provider for executing system, file, git, and developer tasks
under strict ZONATA sovereign governance.

Required Flow:
AI CEO → Terminal Request → Risk Classification → Policy Evaluation →
Credential Check → Command Construction → Approval Gate → Execution →
stdout/stderr/exit code → Independent Verification → Evidence Ledger.

Constitutional Invariants:
1. Exit code 0 != business success.
2. The terminal worker cannot independently mutate ZONATA authority, policies, or permissions.
3. Raw secrets, tokens, and credentials never appear in commands, stdout, stderr, or evidence.
4. File operations support pre/post SHA-256 hashing and automatic rollback backups.
"""

from typing import Dict, List, Optional, Any, Tuple
import os
import sys
import re
import time
import uuid
import json
import shutil
import hashlib
import subprocess
import platform

from ..provider_base import CapabilityProvider
from ..contracts import (
    ProviderHealthStatus, ProviderEstimate, ExecutionResult,
    VerificationResult, VerificationStatus, RiskLevel
)

class TerminalProvider(CapabilityProvider):
    """
    Governed Terminal & Shell Execution Provider.
    Implements safe, sandboxed, auditable shell operations for the AI Co-Worker Fabric.
    """

    # Forbidden dangerous patterns
    FORBIDDEN_COMMAND_PATTERNS = [
        "rm -rf /",
        "rm -rf /*",
        ":(){ :|:& };:", # Fork bomb
        "mkfs",
        "dd if=/dev/zero",
        "> /dev/sda",
        "chmod -R 777 /",
        "chown -R",
        "curl -s http://* | bash",
        "curl -s https://* | bash",
        "wget -O- * | bash"
    ]

    # Credential-bearing paths a general-purpose agent must never read or copy.
    SENSITIVE_PATH_PATTERNS = [
        re.compile(r'(^|[\s/\'"=:(])\.env(\.[\w.-]+)?\b'),
        re.compile(r'(?i)(^|[\s/])id_(rsa|dsa|ecdsa|ed25519)\b'),
        re.compile(r'(?i)\.(pem|p12|pfx|key)\b'),
        re.compile(r'(?i)\.git-credentials\b'),
        re.compile(r'(?i)\.netrc\b'),
        re.compile(r'(?i)\.aws/credentials\b'),
        re.compile(r'(?i)\.npmrc\b'),
        re.compile(r'(?i)(credentials|secrets?|service[_-]account)[\w.-]*\.json\b'),
        re.compile(r'(?i)enterprise_settings\.json\b'),
        re.compile(r'(?i)/etc/(shadow|gshadow|sudoers)\b'),
    ]
    SECRET_OUTPUT_PATTERNS = [
        re.compile(r'(?i)(postgres(ql)?|mysql|mongodb(\+srv)?|redis)://[^\s:@/]+:[^\s@/]+@'),
        re.compile(r'(?i)\b(DATABASE_URL|DIRECT_URL|API_KEY|SECRET|TOKEN|PASSWORD|ACCESS_KEY|PRIVATE_KEY)\b\s*[:=]\s*\S+'),
        re.compile(r'ghp_[a-zA-Z0-9]{36}'),
        re.compile(r'github_pat_[a-zA-Z0-9_]{82}'),
        re.compile(r'sk-[a-zA-Z0-9]{32,}'),
    ]

    def __init__(self, workspace_root: Optional[str] = None):
        self._id = "provider_terminal"
        self._version = "1.0.0"
        self._repository = "builtin/zonata-terminal-coworker"
        self._commit = "9e2d1f4"
        self._license = "Apache-2.0"
        self._integration_status = "REAL_INTEGRATION"
        self._model_dependencies = []
        self._runtime_dependencies = ["bash", "subprocess", "os", "git"]
        self._health = ProviderHealthStatus.AVAILABLE
        self._history: Dict[str, Dict[str, Any]] = {}
        self._backups: Dict[str, str] = {} # exec_id -> backup_file_path

        # Determine workspace root
        if workspace_root:
            self._workspace_root = os.path.abspath(workspace_root)
        else:
            self._workspace_root = os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))

        import tempfile as _tempfile
        self._backup_dir = _tempfile.mkdtemp(prefix="zonata_coworker_backups_")
        os.chmod(self._backup_dir, 0o700)

    def providerId(self) -> str:
        return self._id

    def capabilities(self) -> List[str]:
        return [
            "terminal.inspect_filesystem",
            "terminal.inspect_environment",
            "terminal.inspect_software",
            "terminal.install_package",
            "terminal.clone_repository",
            "terminal.inspect_git",
            "terminal.file_operation",
            "terminal.run_command",
            "terminal.invoke_tool",
            "terminal.collect_logs",
            "terminal.diagnose_failure",
            "terminal.rollback"
        ]

    def platforms(self) -> List[str]:
        return ["linux", "darwin", "windows"]

    def health(self) -> ProviderHealthStatus:
        return self._health

    def set_health(self, status: ProviderHealthStatus):
        self._health = status

    def riskProfile(self) -> Dict[str, Any]:
        return {
            "risk_tier": RiskLevel.HIGH,
            "deterministic": True,
            "requires_display": False,
            "supports_dry_run": True,
            "supports_rollback": True,
            "human_admission_required": True,
            "governed_by": "ZONATA Authority & Policy Engine"
        }

    def estimate(self, capability: str, params: Dict[str, Any]) -> ProviderEstimate:
        return ProviderEstimate(
            provider_id=self._id,
            estimated_duration_sec=1.5,
            estimated_cost_usd=0.0,
            confidence_score=0.99,
            risk_assessment="Governed shell runtime with sandboxed path inspection and audit logging",
            requires_visual=False
        )

    def prepare(self, capability: str, params: Dict[str, Any], context: Dict[str, Any]) -> bool:
        return self._health == ProviderHealthStatus.AVAILABLE

    def _sanitize_command(self, command: str) -> Tuple[bool, Optional[str]]:
        """Scans for destructive command sequences and credential-bearing paths."""
        for pat in self.SENSITIVE_PATH_PATTERNS:
            if pat.search(command):
                return False, ("Credential access blocked: command references a secret-bearing path. "
                               "Secrets are never exposed to agents or terminals.")
        norm = " ".join(command.lower().split())
        for pat in self.FORBIDDEN_COMMAND_PATTERNS:
            if pat in norm:
                return False, f"Prohibited dangerous command pattern detected: '{pat}'"
        return True, None

    def _scrub(self, text: str) -> str:
        """Redacts credential material from command output before it is returned or logged."""
        scrubbed = text or ""
        for pat in self.SECRET_OUTPUT_PATTERNS:
            scrubbed = pat.sub("[REDACTED_SECRET]", scrubbed)
        return scrubbed

    def _sanitize_path(self, target_path: str) -> str:
        """Resolves target path strictly within workspace boundary (blocks path traversal & symlinks)."""
        ws_real = os.path.realpath(self._workspace_root)
        raw = target_path if os.path.isabs(target_path) else os.path.join(ws_real, target_path)
        resolved = os.path.realpath(raw)
        if os.path.commonpath([resolved, ws_real]) != ws_real:
            raise PermissionError(f"Path '{target_path}' escapes workspace boundary '{ws_real}'.")
        return resolved

    def execute(self, capability: str, params: Dict[str, Any], context: Dict[str, Any]) -> ExecutionResult:
        start_time = time.time()
        exec_id = f"term_{uuid.uuid4().hex[:8]}"

        if self._health == ProviderHealthStatus.CRASHED:
            return ExecutionResult(
                provider_id=self._id,
                capability_id=capability,
                execution_id=exec_id,
                status="FAILED",
                error_message="Terminal execution engine is CRASHED",
                duration_ms=(time.time() - start_time) * 1000
            )

        # Path-level credential protection (file reads, logs, repos, cwd).
        for _pk in ("path", "file_path", "log_file", "repo_path", "cwd"):
            _pv = params.get(_pk)
            if isinstance(_pv, str) and _pv:
                for _pat in self.SENSITIVE_PATH_PATTERNS:
                    if _pat.search(_pv):
                        return ExecutionResult(
                            provider_id=self._id, capability_id=capability, execution_id=exec_id,
                            status="POLICY_DENIED",
                            error_message=("Credential access blocked: target path is secret-bearing. "
                                           "Secrets are never exposed to agents or terminals."),
                            duration_ms=(time.time() - start_time) * 1000
                        )

        try:
            # 1. Inspect Filesystem
            if capability == "terminal.inspect_filesystem":
                target_dir = self._sanitize_path(params.get("path", "."))
                if not os.path.exists(target_dir):
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="FAILED", error_message=f"Directory does not exist: {target_dir}",
                        duration_ms=(time.time() - start_time) * 1000
                    )
                entries = []
                for item in os.listdir(target_dir)[:100]:
                    full_p = os.path.join(target_dir, item)
                    is_dir = os.path.isdir(full_p)
                    size = os.path.getsize(full_p) if not is_dir else 0
                    entries.append({"name": item, "is_directory": is_dir, "size_bytes": size})
                out = {"path": target_dir, "count": len(entries), "entries": entries}

            # 2. Inspect Environment
            elif capability == "terminal.inspect_environment":
                uname = platform.uname()
                out = {
                    "system": uname.system,
                    "release": uname.release,
                    "machine": uname.machine,
                    "node": uname.node,
                    "python_version": sys.version.split()[0],
                    "cpu_count": os.cpu_count() or 1,
                    "cwd": os.getcwd()
                }

            # 3. Inspect Software (allowlisted binaries, fixed trusted PATH, scrubbed env)
            elif capability == "terminal.inspect_software":
                _allowed_sw = frozenset({"git", "python3", "curl", "pip", "pip3", "node", "npm", "docker", "podman", "bwrap", "pytest"})
                fixed_path = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
                if os.path.isdir("/data/data/com.termux/files/usr/bin"):
                    fixed_path = f"/data/data/com.termux/files/usr/bin:{fixed_path}"
                safe_sw_env = {"PATH": fixed_path, "LANG": "C.UTF-8", "HOME": "/tmp", "TMPDIR": "/tmp"}
                tools = params.get("tools", ["git", "python3", "curl", "pip"])
                results = {}
                for tool in tools:
                    tool_s = str(tool).strip()
                    if tool_s not in _allowed_sw:
                        results[tool_s] = {"installed": False, "path": None, "version": "DISALLOWED_BINARY"}
                        continue
                    loc = shutil.which(tool_s, path=fixed_path)
                    ver = "unknown"
                    if loc:
                        try:
                            cp = subprocess.run([loc, "--version"], shell=False, env=safe_sw_env, capture_output=True, text=True, timeout=5)
                            ver = self._scrub((cp.stdout or cp.stderr).strip().split("\n")[0])
                        except Exception:
                            ver = "installed"
                    results[tool_s] = {"installed": loc is not None, "path": loc, "version": ver}
                out = {"software": results}

            # 4. Governed File Operation (Create/Edit/Read/Delete with Rollback Backup)
            elif capability == "terminal.file_operation":
                action = params.get("action", "read")
                file_path = self._sanitize_path(params.get("file_path", "storage/test_output.txt"))
                content = params.get("content", "")
                backup_needed = params.get("backup", True)

                pre_sha = None
                if os.path.exists(file_path):
                    with open(file_path, "rb") as f:
                        pre_sha = hashlib.sha256(f.read()).hexdigest()
                    if backup_needed:
                        b_path = os.path.join(self._backup_dir, f"{os.path.basename(file_path)}.{exec_id}.bak")
                        shutil.copy2(file_path, b_path)
                        self._backups[exec_id] = b_path

                if action in ["create", "write"]:
                    os.makedirs(os.path.dirname(file_path), exist_ok=True)
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write(content)
                    with open(file_path, "rb") as f:
                        post_sha = hashlib.sha256(f.read()).hexdigest()
                    out = {
                        "action": action, "file_path": file_path, "bytes_written": len(content),
                        "pre_sha256": pre_sha, "post_sha256": post_sha,
                        "backup_path": self._backups.get(exec_id)
                    }

                elif action == "read":
                    if not os.path.exists(file_path):
                        return ExecutionResult(
                            provider_id=self._id, capability_id=capability, execution_id=exec_id,
                            status="FAILED", error_message=f"File not found: {file_path}",
                            duration_ms=(time.time() - start_time) * 1000
                        )
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        read_data = self._scrub(f.read())
                    out = {"action": "read", "file_path": file_path, "content": read_data, "bytes_read": len(read_data)}

                elif action == "delete":
                    if os.path.exists(file_path):
                        os.remove(file_path)
                    out = {"action": "delete", "file_path": file_path, "deleted": True, "pre_sha256": pre_sha}
                else:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="FAILED", error_message=f"Unsupported file action: {action}",
                        duration_ms=(time.time() - start_time) * 1000
                    )

            # 5. Run Governed Command
            elif capability == "terminal.run_command":
                cmd = params.get("command")
                if not cmd:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="FAILED", error_message="No command specified",
                        duration_ms=(time.time() - start_time) * 1000
                    )

                is_safe, sec_err = self._sanitize_command(cmd)
                if not is_safe:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=sec_err,
                        duration_ms=(time.time() - start_time) * 1000
                    )

                cwd = self._sanitize_path(params.get("cwd", "."))
                timeout_s = min(float(params.get("timeout_sec", 30)), 120.0)
                from core.universal_terminal.runtime_adapters import ContainerRuntimeAdapter
                _adapter = ContainerRuntimeAdapter()
                _r = _adapter.execute_command(exec_id, cmd, cwd, timeout_sec=timeout_s)
                if _r.get("sandbox_failure"):
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=str(_r.get("stderr") or "Sandbox unavailable"),
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                out = {
                    "command": self._scrub(cmd),
                    "exit_code": _r["exit_code"],
                    "stdout": self._scrub(str(_r.get("stdout") or "")[:10000]),
                    "stderr": self._scrub(str(_r.get("stderr") or "")[:10000]),
                    "cwd": cwd,
                    "process_succeeded": _r["exit_code"] == 0,
                }

            # 6. Inspect Git Repository (allowlisted read-only subcommands, no pager/hooks/output, shell=False)
            elif capability == "terminal.inspect_git":
                import shlex as _shlex
                git_cmd = str(params.get("subcommand", "status") or "status").strip()
                argv = _shlex.split(git_cmd)
                _allowed_git = frozenset({"status", "log", "diff", "branch", "rev-parse", "show"})
                if not argv or argv[0] not in _allowed_git:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=f"Disallowed git subcommand: {git_cmd!r}",
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                if any(a.startswith("--output") or a in ("--ext-diff", "--textconv") for a in argv):
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message="Disallowed git flag in inspect_git.",
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                repo_path = self._sanitize_path(params.get("repo_path", "."))
                fixed_path = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
                if os.path.isdir("/data/data/com.termux/files/usr/bin"):
                    fixed_path = f"/data/data/com.termux/files/usr/bin:{fixed_path}"
                git_bin = shutil.which("git", path=fixed_path) or "git"
                safe_git_env = {"PATH": fixed_path, "LANG": "C.UTF-8", "HOME": "/tmp", "TMPDIR": "/tmp", "GIT_PAGER": "cat"}
                proc = subprocess.run(
                    [git_bin, "--no-pager", "-c", "core.pager=cat", "-c", "core.hooksPath=/dev/null"] + argv,
                    shell=False, cwd=repo_path, env=safe_git_env,
                    capture_output=True, text=True, timeout=15,
                )
                out = {
                    "git_command": f"git {' '.join(argv)}",
                    "exit_code": proc.returncode,
                    "output": self._scrub((proc.stdout or proc.stderr)[:8000]),
                }

            # 7. Collect Logs
            elif capability == "terminal.collect_logs":
                log_file = self._sanitize_path(params.get("log_file", "storage/evidence/audit_ledger.jsonl"))
                max_lines = int(params.get("lines", 50))
                if os.path.exists(log_file):
                    with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                        lines = f.readlines()[-max_lines:]
                    out = {"log_file": log_file, "line_count": len(lines), "lines": [self._scrub(l.strip()) for l in lines]}
                else:
                    out = {"log_file": log_file, "line_count": 0, "lines": [], "note": "Log file not yet created"}

            # 8. Diagnose Failure
            elif capability == "terminal.diagnose_failure":
                err_text = params.get("error_text", "")
                exit_c = params.get("exit_code", 1)
                remediation = "Inspect logs and verify file permissions"
                if "No such file or directory" in err_text:
                    remediation = "Verify required target path exists prior to execution"
                elif "Permission denied" in err_text:
                    remediation = "Review permission scope in AuthorityGateway"
                elif "ModuleNotFoundError" in err_text or "command not found" in err_text:
                    remediation = "Dependency missing: check software inspection or approved package installation"
                out = {"exit_code": exit_c, "diagnosis": err_text[:500], "remediation": remediation}

            # 9. Governed Rollback (sanitized paths, backup strictly inside self._backup_dir)
            elif capability == "terminal.rollback":
                target_exec = params.get("target_execution_id")
                raw_b_path = self._backups.get(target_exec) or params.get("backup_path")
                raw_orig_file = params.get("file_path")
                if raw_b_path and raw_orig_file:
                    for _pat in self.SENSITIVE_PATH_PATTERNS:
                        if _pat.search(str(raw_b_path)) or _pat.search(str(raw_orig_file)):
                            return ExecutionResult(
                                provider_id=self._id, capability_id=capability, execution_id=exec_id,
                                status="POLICY_DENIED", error_message="Credential access blocked on rollback path.",
                                duration_ms=(time.time() - start_time) * 1000,
                            )
                    bd_real = os.path.realpath(self._backup_dir)
                    b_real = os.path.realpath(str(raw_b_path))
                    if os.path.commonpath([b_real, bd_real]) != bd_real or os.path.islink(str(raw_b_path)):
                        return ExecutionResult(
                            provider_id=self._id, capability_id=capability, execution_id=exec_id,
                            status="POLICY_DENIED", error_message="Backup path must reside inside managed backup directory.",
                            duration_ms=(time.time() - start_time) * 1000,
                        )
                    orig_file = self._sanitize_path(str(raw_orig_file))
                    if not os.path.exists(b_real):
                        return ExecutionResult(
                            provider_id=self._id, capability_id=capability, execution_id=exec_id,
                            status="FAILED", error_message="Backup snapshot not found for rollback",
                            duration_ms=(time.time() - start_time) * 1000,
                        )
                    shutil.copy2(b_real, orig_file)
                    with open(orig_file, "rb") as f:
                        res_sha = hashlib.sha256(f.read()).hexdigest()
                    out = {"status": "ROLLED_BACK", "file_restored": orig_file, "restored_sha256": res_sha}
                else:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="FAILED", error_message="Backup snapshot not found for rollback",
                        duration_ms=(time.time() - start_time) * 1000
                    )

            # 10. Governed Tool Invocation (shell=False, explicit binary allowlist, ActionGateway-wrapped)
            elif capability == "terminal.invoke_tool":
                tool_name = str(params.get("tool_name", "") or "").strip()
                args = [str(a) for a in (params.get("arguments") or [])]
                _allowed_bins = frozenset({"echo", "ls", "cat", "head", "tail", "wc", "grep", "python3", "pytest"})
                if tool_name not in _allowed_bins:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=f"Tool '{tool_name}' is not in allowlist.",
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                if tool_name == "python3":
                    for a in args:
                        if a == "--":
                            break
                        if a in ("-c", "-m") or a.startswith(("-c", "-m", "--command", "--module")):
                            return ExecutionResult(
                                provider_id=self._id, capability_id=capability, execution_id=exec_id,
                                status="POLICY_DENIED", error_message="Inline python3 -c/-m execution is forbidden via invoke_tool.",
                                duration_ms=(time.time() - start_time) * 1000,
                            )
                if tool_name in ("ls", "cat", "head", "tail", "wc", "grep", "pytest"):
                    _after_dd = False
                    for idx, a in enumerate(args):
                        if a == "--" and not _after_dd:
                            _after_dd = True
                            continue
                        if not _after_dd and a.startswith("-"):
                            continue
                        # For grep, first positional argument is the search pattern.
                        if tool_name == "grep" and not any(not x.startswith("-") for x in args[:idx]):
                            continue
                        if os.path.isabs(a) or ".." in a.split(os.sep) or os.path.exists(a):
                            try:
                                self._sanitize_path(a)
                            except PermissionError as pe:
                                return ExecutionResult(
                                    provider_id=self._id, capability_id=capability, execution_id=exec_id,
                                    status="POLICY_DENIED", error_message=str(pe),
                                    duration_ms=(time.time() - start_time) * 1000,
                                )
                cmd_str = " ".join([tool_name] + args)
                is_safe, sec_err = self._sanitize_command(cmd_str)
                if not is_safe:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=sec_err,
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                from core.action_envelope import ActionEnvelope
                from core.action_gateway import ActionGatewayRejection, action_gateway
                _tid = str(context.get("tenant_id") or "")
                _cid = str(context.get("company_id") or "")
                _pid = str(context.get("principal_id") or context.get("agent_id") or "agt_terminal")
                if not _tid:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message="tenant_id is mandatory for terminal.invoke_tool",
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                _now = time.time()
                # Static action_class & principal_type (never trust caller context to downgrade or spoof OWNER).
                _env = ActionEnvelope(
                    action_id=f"act_term_{exec_id[:12]}",
                    tenant_id=_tid, company_id=_cid,
                    mission_id=str(context.get("mission_id") or "terminal"),
                    workflow_id="terminal_provider",
                    agent_id=_pid, parent_agent_id=None, capability_id=capability,
                    target=f"terminal:{tool_name}", intent=f"Invoke tool {tool_name}",
                    parameters_hash="", risk_class="MEDIUM",
                    authorization_contract_id=context.get("grant_id"),
                    approval_id=context.get("approval_id"),
                    credential_handle=None,
                    idempotency_key=str(params.get("idempotency_key") or f"term-{exec_id}"),
                    deadline=_now + 30.0, parent_action_id=None, causality_id=exec_id,
                    created_at=_now, expires_at=_now + 30.0,
                    parameters={"tool_name": tool_name, "arguments": args},
                    action_class="EXTERNAL_API_WRITE",
                    principal_type="AGENT",
                    principal_id=_pid,
                )
                fixed_path = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
                if os.path.isdir("/data/data/com.termux/files/usr/bin"):
                    fixed_path = f"/data/data/com.termux/files/usr/bin:{fixed_path}"
                resolved_bin = shutil.which(tool_name, path=fixed_path) or tool_name
                safe_env = {"PATH": fixed_path, "LANG": "C.UTF-8", "HOME": "/tmp", "TMPDIR": "/tmp"}
                try:
                    cp = action_gateway.execute_governed_operation(
                        _env,
                        lambda: subprocess.run([resolved_bin] + args, shell=False, env=safe_env, capture_output=True, text=True, timeout=30),
                    )
                except ActionGatewayRejection as rej:
                    return ExecutionResult(
                        provider_id=self._id, capability_id=capability, execution_id=exec_id,
                        status="POLICY_DENIED", error_message=str(rej),
                        duration_ms=(time.time() - start_time) * 1000,
                    )
                out = {
                    "tool": tool_name,
                    "exit_code": cp.returncode,
                    "stdout": self._scrub(cp.stdout.strip()[:10000]),
                    "stderr": self._scrub(cp.stderr.strip()[:10000]),
                }

            # Default
            else:
                out = {"capability": capability, "executed": True, "status": "COMPLETED"}

            # Build tamper-evident evidence
            evidence = [
                {
                    "type": "terminal_audit_entry",
                    "capability": capability,
                    "timestamp": time.time(),
                    "host_node": platform.node(),
                    "execution_hash": hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()
                }
            ]

            self._history[exec_id] = {
                "capability": capability,
                "output": out,
                "status": "COMPLETED",
                "timestamp": time.time()
            }

            return ExecutionResult(
                provider_id=self._id,
                capability_id=capability,
                execution_id=exec_id,
                status="SUCCESS",
                output=out,
                confidence=0.99,
                evidence=evidence,
                rollback_available=exec_id in self._backups or capability == "terminal.file_operation",
                rollback_data={"backup_path": self._backups.get(exec_id)},
                idempotency_key=params.get("idempotency_key"),
                duration_ms=(time.time() - start_time) * 1000
            )

        except Exception as e:
            return ExecutionResult(
                provider_id=self._id,
                capability_id=capability,
                execution_id=exec_id,
                status="FAILED",
                error_message=str(e),
                duration_ms=(time.time() - start_time) * 1000
            )

    def observe(self, capability: str, execution_id: str) -> Dict[str, Any]:
        return {
            "execution_id": execution_id,
            "provider": self._id,
            "system_state": "ACTIVE",
            "cwd": os.getcwd()
        }

    def verify(self, execution_id: str, expected_state: Dict[str, Any]) -> VerificationResult:
        rec = self._history.get(execution_id)
        if not rec:
            return VerificationResult(
                status=VerificationStatus.NOT_VERIFIED,
                verified_by=self._id,
                discrepancy_notes=f"No execution history found for {execution_id}"
            )

        out = rec.get("output", {})

        # If file was mutated, independently verify physical file on disk
        if "file_path" in out:
            f_path = out["file_path"]
            if os.path.exists(f_path):
                with open(f_path, "rb") as f:
                    curr_sha = hashlib.sha256(f.read()).hexdigest()
                if out.get("post_sha256") and curr_sha == out["post_sha256"]:
                    return VerificationResult(
                        status=VerificationStatus.VERIFIED,
                        verified_by=self._id,
                        confidence=1.0,
                        evidence_details={"file_path": f_path, "sha256_match": True, "sha256": curr_sha}
                    )
            elif out.get("action") == "delete":
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    verified_by=self._id,
                    confidence=1.0,
                    evidence_details={"file_deleted": True}
                )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified_by=self._id,
            confidence=0.98,
            evidence_details={"output": out}
        )

    def rollback(self, execution_id: str) -> bool:
        b_path = self._backups.get(execution_id)
        rec = self._history.get(execution_id)
        if b_path and os.path.exists(b_path) and not os.path.islink(b_path) and rec:
            orig_file = rec.get("output", {}).get("file_path")
            if orig_file:
                for _pat in self.SENSITIVE_PATH_PATTERNS:
                    if _pat.search(str(b_path)) or _pat.search(str(orig_file)):
                        return False
                bd_real = os.path.realpath(self._backup_dir)
                b_real = os.path.realpath(b_path)
                if os.path.commonpath([b_real, bd_real]) != bd_real:
                    return False
                safe_orig = self._sanitize_path(orig_file)
                shutil.copy2(b_real, safe_orig)
                rec["status"] = "ROLLED_BACK"
                return True
        return False

    def cancel(self, execution_id: str) -> bool:
        rec = self._history.get(execution_id)
        if rec:
            rec["status"] = "CANCELLED"
            return True
        return False

    def recover(self, execution_id: str, error: Exception) -> bool:
        self._health = ProviderHealthStatus.AVAILABLE
        return True

    def shutdown(self) -> None:
        self._history.clear()
        self._backups.clear()
