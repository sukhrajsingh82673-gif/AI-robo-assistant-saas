"""
ZONATA / URA Universal Linux Terminal Execution Fabric — Verification Engine
Enforces independent postcondition verification.
Mandatory Invariant: EXIT CODE 0 != TASK SUCCESS.
Distinguishes: COMMAND_EXECUTED, COMMAND_SUCCEEDED, TASK_VERIFIED, BUSINESS_OBJECTIVE_ACHIEVED.
"""

from typing import Dict, List, Optional, Any, Tuple
import os
import sys
import hashlib
import subprocess
import time
import urllib.request
import json
import logging

from .models import (
    SemanticExecutionState, VerificationPostcondition, TerminalSession
)

logger = logging.getLogger("zonata.terminal.verification")

class TerminalVerificationEngine:
    """
    Independent Verification Engine.
    Validates real postconditions using empirical ground truth, not self-narrative.
    """

    @classmethod
    def verify_postconditions(
        cls,
        session: TerminalSession,
        postconditions: List[VerificationPostcondition]
    ) -> Tuple[bool, List[VerificationPostcondition]]:
        """Evaluates each postcondition independently."""
        all_passed = True
        evaluated = []

        for cond in postconditions:
            cond_passed, actual_val, detail = cls._evaluate_condition(cond)
            cond.passed = cond_passed
            cond.actual_value = actual_val
            cond.evidence_detail = detail
            if not cond_passed:
                all_passed = False
            evaluated.append(cond)
            session.log(f"Verification '{cond.name}': {'PASSED' if cond_passed else 'FAILED'} ({detail})")

        return all_passed, evaluated

    @classmethod
    def _evaluate_condition(cls, cond: VerificationPostcondition) -> Tuple[bool, Any, str]:
        c_type = cond.check_type
        exp = cond.expected_value

        # 1. FILE_EXISTS
        if c_type == "FILE_EXISTS":
            path = str(exp)
            exists = os.path.exists(path)
            detail = f"File {path} exists={exists}"
            return exists, exists, detail

        # 2. FILE_SHA256
        elif c_type == "FILE_SHA256":
            path, expected_hash = exp if isinstance(exp, (list, tuple)) else (exp, "")
            if not os.path.exists(path):
                return False, None, f"File {path} does not exist for SHA-256 check."
            with open(path, "rb") as f:
                actual_hash = hashlib.sha256(f.read()).hexdigest()
            passed = (actual_hash == expected_hash)
            return passed, actual_hash, f"Hash match={passed} (actual: {actual_hash[:8]}, expected: {expected_hash[:8]})"

        _fp = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        if os.path.isdir("/data/data/com.termux/files/usr/bin"):
            _fp = f"/data/data/com.termux/files/usr/bin:{_fp}"
        _safe_env = {"PATH": _fp, "LANG": "C.UTF-8", "HOME": "/tmp"}

        # 3. BINARY_FUNCTIONAL_TEST (shell=False, scrubbed env, no command chaining)
        if c_type == "BINARY_FUNCTIONAL_TEST":
            import shlex
            binary, test_arg, expected_sub = exp
            try:
                argv = [str(binary)] + shlex.split(str(test_arg))
                proc = subprocess.run(argv, shell=False, env=_safe_env, capture_output=True, text=True, timeout=10)
                output = proc.stdout + proc.stderr
                passed = proc.returncode == 0 and (expected_sub in output)
                return passed, proc.returncode, f"Binary test code={proc.returncode}, substring match={expected_sub in output}"
            except Exception as e:
                return False, str(e), f"Binary functional test error: {str(e)}"

        # 4. PORT_LISTENING
        elif c_type == "PORT_LISTENING":
            port = int(exp)
            import socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            res = sock.connect_ex(("127.0.0.1", port))
            sock.close()
            passed = (res == 0)
            return passed, res, f"Port {port} connection response={res} (0=connected)"

        # 5. HEALTH_URL_OK (delegates to core.net_safety.pinned_http_request: DNS pin + redirect SSRF checks)
        elif c_type == "HEALTH_URL_OK":
            import urllib.parse
            url = str(exp)
            try:
                parsed = urllib.parse.urlparse(url)
                if parsed.scheme not in ("http", "https"):
                    return False, "BLOCKED_SCHEME", f"Unsupported URL scheme: {parsed.scheme}"
                host = (parsed.hostname or "").strip().lower()
                is_loopback = host in ("localhost", "127.0.0.1", "::1")
                from core.net_safety import SSRFError, pinned_http_request
                try:
                    status_code, _hdrs, _body = pinned_http_request(
                        url,
                        headers={"User-Agent": "ZONATA-Verifier/1.0"},
                        timeout=3.0,
                        max_bytes=65536,
                        allow_loopback=is_loopback,
                    )
                except SSRFError as se:
                    return False, "SSRF_BLOCKED", f"SSRF blocked: {se}"
                passed = (status_code == 200)
                return passed, status_code, f"HTTP {url} returned {status_code}"
            except Exception as e:
                return False, str(e), f"HTTP health check failed: {str(e)}"

        # 6. COMMAND_OUTPUT_MATCH (shell=False, scrubbed env)
        elif c_type == "COMMAND_OUTPUT_MATCH":
            import shlex
            cmd, expected_sub = exp
            try:
                argv = list(cmd) if isinstance(cmd, (list, tuple)) else shlex.split(str(cmd))
                proc = subprocess.run(argv, shell=False, env=_safe_env, capture_output=True, text=True, timeout=10)
                output = proc.stdout + proc.stderr
                passed = expected_sub in output
                return passed, output[:200], f"Substring match={passed}"
            except Exception as e:
                return False, str(e), f"Command check error: {str(e)}"

        # 7. FILE_REGEX_MATCH
        elif c_type == "FILE_REGEX_MATCH":
            path, pattern = exp if isinstance(exp, (list, tuple)) else (exp, ".*")
            if not os.path.exists(path):
                return False, None, f"File {path} does not exist for regex verification."
            import re
            try:
                with open(path, "r", errors="ignore") as f:
                    content = f.read()
                matched = bool(re.search(pattern, content))
                return matched, matched, f"Regex '{pattern}' matched={matched} in {path}"
            except Exception as e:
                return False, str(e), f"Regex check error: {str(e)}"

        # 8. DIR_CONTAINS_FILES
        elif c_type == "DIR_CONTAINS_FILES":
            directory, expected_files = exp if isinstance(exp, (list, tuple)) else (exp, [])
            if not os.path.isdir(directory):
                return False, None, f"Directory {directory} does not exist."
            actual_files = set(os.listdir(directory))
            missing = [f for f in expected_files if f not in actual_files]
            passed = (len(missing) == 0)
            return passed, list(actual_files)[:10], f"Directory contains required files. Missing={missing}"

        # 9. PROCESS_RUNNING (shell=False, scrubbed env)
        elif c_type == "PROCESS_RUNNING":
            proc_identifier = str(exp)
            try:
                proc = subprocess.run(["ps", "aux"], shell=False, env=_safe_env, capture_output=True, text=True, timeout=5)
                passed = proc_identifier in proc.stdout
                return passed, passed, f"Process '{proc_identifier}' running={passed}"
            except Exception as e:
                return False, str(e), f"Process check error: {str(e)}"

        # 10. JSON_FIELD_MATCH
        elif c_type == "JSON_FIELD_MATCH":
            path, field_name, expected_val = exp
            if not os.path.exists(path):
                return False, None, f"File {path} does not exist."
            try:
                with open(path, "r") as f:
                    data = json.load(f)
                actual_val = data.get(field_name)
                passed = (actual_val == expected_val)
                return passed, actual_val, f"JSON field '{field_name}' match={passed} (actual: {actual_val}, expected: {expected_val})"
            except Exception as e:
                return False, str(e), f"JSON check error: {str(e)}"

        # 11. NO_FAILING_TESTS (shell=False, scrubbed env)
        elif c_type == "NO_FAILING_TESTS":
            import shlex
            try:
                argv = list(exp) if isinstance(exp, (list, tuple)) else shlex.split(str(exp))
                proc = subprocess.run(argv, shell=False, env=_safe_env, capture_output=True, text=True, timeout=30)
                out = proc.stdout + proc.stderr
                passed = (proc.returncode == 0) and ("FAILED" not in out) and ("ERROR" not in out)
                return passed, proc.returncode, f"Test execution returned code={proc.returncode}, clean={passed}"
            except Exception as e:
                return False, str(e), f"Test suite run error: {str(e)}"

        return False, None, f"Unknown check type: {c_type}"
