"""
ZONATA Standalone Host Agent Runtime
====================================
OpenCode Step 3B: Host agent executing on user workstation.
Enforces:
- Rule 23: Consent enforced on host (local allowlists, cloud cannot widen).
- Rule 24: Private keys never leave the machine.
- Deny-by-default for password managers, banking, and OS security apps.
- Emergency physical kill switch.
"""

from __future__ import annotations
import json
import logging
import os
import secrets
import time
import uuid
from typing import Callable, Dict, List, Optional, Any, Set, Tuple

from cryptography.hazmat.primitives.asymmetric import ed25519

from core.db import db
from core.host.types import (
    GrantMode,
    GrantScope,
    GrantEventType,
    HostGrantRecord,
    DENIED_BY_DEFAULT_APPS,
    HostSecurityViolation,
    OutOfGrantError,
    DeniedByDefaultError,
)
from core.host.session import HostSessionManager
from core.host.perception import (
    BoundingRect,
    AccessibilityTree,
    AccessibilityNode,
    PerceptionLayer,
    PerceptionSnapshot,
    DesktopPerceptionEngine,
)
from core.host.interaction import (
    InteractionPrimitive,
    InteractionResult,
    OutOfGrantCoordinatesError,
    HumanPhysicalOverrideError,
    PhysicalSpeedThrottler,
    HumanOverrideDetector,
    DesktopInteractionDispatcher,
)

logger = logging.getLogger("zonata.host.agent")


class ZonataHostAgent:
    """
    Lightweight sovereign agent daemon installed on the owner's computer.
    Connects outbound only to cloud; all command consent is verified locally.
    """

    def __init__(
        self,
        device_name: str = "Workstation",
        os_type: str = "linux",
        host_executor: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        tenant_id: Optional[str] = None,
        company_id: Optional[str] = None,
        device_id: Optional[str] = None,
    ):
        self.device_name = device_name
        self.os_type = os_type
        self.host_executor = host_executor
        self.device_id: Optional[str] = device_id
        self.tenant_id: Optional[str] = tenant_id
        self.company_id: Optional[str] = company_id

        # Sovereign keypair generated in memory; never leaves this instance and never persisted in DB
        self._signer = ed25519.Ed25519PrivateKey.generate()
        self._verifier = self._signer.public_key()

        # Local grant store enforced on the machine itself
        self._local_grants: Dict[str, HostGrantRecord] = {}
        self._kill_switch_engaged: bool = False
        self._active_session_id: Optional[str] = None
        self._sequence_counter: int = 0

        # Sub-Step 3C Desktop Perception & Interaction Engines
        self.perception_engine = DesktopPerceptionEngine()
        self.interaction_dispatcher = DesktopInteractionDispatcher()

    @property
    def public_key_hex(self) -> str:
        return self._verifier.public_bytes_raw().hex()

    def get_public_key_pem(self) -> str:
        return self.public_key_hex

    def sign_envelope(
        self,
        session_id: str,
        sequence_no: int,
        timestamp: float,
        nonce: str,
        payload: Dict[str, Any],
    ) -> str:
        """Signs an outbound envelope using the host's private key."""
        canonical_bytes = HostSessionManager.canonical_envelope_bytes(
            session_id, sequence_no, timestamp, nonce, payload
        )
        signature = self._signer.sign(canonical_bytes)
        return signature.hex()

    def create_outbound_envelope(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Packages a payload into a signed envelope with sequence counter and nonce."""
        if not self._active_session_id:
            raise HostSecurityViolation("Host agent has no active session.")

        self._sequence_counter += 1
        seq = self._sequence_counter
        ts = time.time()
        nonce = secrets.token_hex(16)
        sig_hex = self.sign_envelope(self._active_session_id, seq, ts, nonce, payload)

        return {
            "session_id": self._active_session_id,
            "device_id": self.device_id,
            "sequence_no": seq,
            "timestamp": ts,
            "nonce": nonce,
            "payload": payload,
            "signature": sig_hex,
            "public_key": self.public_key_hex,
        }

    def sync_local_grant(self, grant: HostGrantRecord) -> None:
        """Stores or updates a grant in the local host store."""
        self._local_grants[grant.grant_id] = grant

    def trigger_kill_switch(self, actor: str = "HUMAN_PHYSICAL") -> bool:
        """
        Emergency halt triggered by global hotkey, tray button, or safety monitor.
        Immediately halts execution, drops session, and reports to cloud.
        """
        self._kill_switch_engaged = True
        self.interaction_dispatcher.override_detector.trigger_physical_override(f"HOST_PHYSICAL_KILL_SWITCH_TRIGGERED_BY_{actor}")
        logger.critical(f"HOST KILL SWITCH TRIGGERED by {actor} on {self.device_name}!")

        if self._active_session_id:
            try:
                HostSessionManager.halt_session(
                    session_id=self._active_session_id,
                    reason=f"HOST_PHYSICAL_KILL_SWITCH_TRIGGERED_BY_{actor}",
                    actor_id=actor,
                    tenant_id=self.tenant_id,
                )
            except Exception as e:
                logger.error(f"Error halting cloud session from kill switch: {e}")

        # Record kill switch event in grant events
        if self.device_id and self.tenant_id:
            now = time.time()
            sql = """
            INSERT INTO grant_events (
                event_id, grant_id, device_id, tenant_id, company_id,
                event_type, details, actor_id, actor_type, timestamp
            ) VALUES (
                :event_id, NULL, :device_id, :tenant_id, :company_id,
                :event_type, :details, :actor_id, :actor_type, :timestamp
            )
            """
            try:
                from core.db import tenant_scope
                with tenant_scope(self.tenant_id, self.company_id):
                    with db.get_connection() as conn:
                        conn.execute(sql, {
                            "event_id": f"gev_{uuid.uuid4().hex[:12]}",
                            "device_id": self.device_id,
                            "tenant_id": self.tenant_id,
                            "company_id": self.company_id or "default",
                            "event_type": GrantEventType.KILL_SWITCH_ENGAGED.value,
                            "details": json.dumps({"source": "LOCAL_PHYSICAL_KILL_SWITCH", "actor": actor}),
                            "actor_id": actor,
                            "actor_type": "HUMAN_PHYSICAL",
                            "timestamp": now,
                        })
                        if hasattr(conn, "commit"):
                            conn.commit()
            except Exception as exc:
                logger.warning("Failed to persist host kill-switch event for %s: %s", self.device_id, exc)

        return True

    def reset_kill_switch_for_test(self) -> None:
        """Resets the kill switch flag for explicit dev/test environments only."""
        from core.runtime_env import is_dev_environment
        if not is_dev_environment():
            raise PermissionError("reset_kill_switch_for_test is forbidden outside dev/test environments.")
        self._kill_switch_engaged = False
        self.interaction_dispatcher.override_detector.reset()

    def trigger_physical_override(self, reason: str = "HUMAN_PHYSICAL_INPUT_DETECTED") -> None:
        """Called when a physical human mouse/keyboard action is detected on the workstation."""
        self.trigger_kill_switch(actor="HUMAN_PHYSICAL")

    def perceive_window(
        self,
        window_bounds: BoundingRect,
        accessibility_data: Optional[Dict[str, Any]] = None,
        frame_metadata: Optional[Dict[str, Any]] = None,
        force_vision: bool = False,
        is_high_impact: bool = False,
        visual_inspection_task: bool = False,
        prompt_override: Optional[str] = None,
    ) -> PerceptionSnapshot:
        """Executes two-tier perception over the granted window bounds."""
        if self._kill_switch_engaged or self.interaction_dispatcher.override_detector.is_override_active:
            raise HostSecurityViolation("Host kill switch or human override is engaged. Perception halted.")
        return self.perception_engine.perceive(
            tenant_id=self.tenant_id or "default_tenant",
            company_id=self.company_id or "default_company",
            window_bounds=window_bounds,
            accessibility_data=accessibility_data,
            frame_metadata=frame_metadata,
            force_vision=force_vision,
            is_high_impact=is_high_impact,
            visual_inspection_task=visual_inspection_task,
            prompt_override=prompt_override,
        )

    def dispatch_gui_action(
        self,
        primitive: InteractionPrimitive,
        window_bounds: BoundingRect,
        relative_coords: Optional[Tuple[int, int]] = None,
        drag_end_relative: Optional[Tuple[int, int]] = None,
        text: Optional[str] = None,
        key_name: Optional[str] = None,
        scroll_delta: Optional[int] = None,
    ) -> InteractionResult:
        """Executes a GUI interaction primitive with coordinate and physical rate bounds."""
        if self._kill_switch_engaged or self.interaction_dispatcher.override_detector.is_override_active:
            raise HostSecurityViolation("Host kill switch or human override is engaged. Interaction halted.")
        return self.interaction_dispatcher.dispatch(
            tenant_id=self.tenant_id or "default_tenant",
            company_id=self.company_id or "default_company",
            primitive=primitive,
            window_bounds=window_bounds,
            relative_coords=relative_coords,
            drag_end_relative=drag_end_relative,
            text=text,
            key_name=key_name,
            scroll_delta=scroll_delta,
        )

    def execute_command(self, command_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Enforces Rule 23 (Consent on host): evaluates incoming action against local grants.
        Rejects out-of-grant commands, deny-by-default apps, and observe-mode inputs.
        """
        # 1. Physical Kill Switch Check
        if self._kill_switch_engaged:
            raise HostSecurityViolation("Host kill switch is engaged. All host automation is halted.")

        app_name_raw = str(command_payload.get("app_name", "")).strip()
        app_base = os.path.basename(app_name_raw.replace("\\", "/")).lower()
        for ext in (".exe", ".app", ".bin", ".sh"):
            if app_base.endswith(ext):
                app_base = app_base[:-len(ext)]
                break
        app_name = app_name_raw.lower()
        action_type = str(command_payload.get("action_type", "")).lower().strip()
        action_class = str(command_payload.get("action_class", "READ_ONLY")).upper().strip()
        now = time.time()

        # 2. Deny-by-default Applications Check
        if app_name in DENIED_BY_DEFAULT_APPS or app_base in DENIED_BY_DEFAULT_APPS:
            has_explicit_app_grant = False
            for grant in self._local_grants.values():
                if grant.status == "ACTIVE" and grant.valid_from <= now < grant.valid_until:
                    grant_apps_norm = {a.lower() for a in grant.allowed_apps} | {os.path.basename(a.replace("\\", "/")).lower() for a in grant.allowed_apps}
                    if app_name in grant_apps_norm or app_base in grant_apps_norm:
                        has_explicit_app_grant = True
                        break

            human_explicit_confirmed = command_payload.get("human_explicit_confirmation") is True
            if not (has_explicit_app_grant and human_explicit_confirmed):
                # Record denial event
                self._record_command_event(GrantEventType.COMMAND_DENIED, command_payload, "DENIED_BY_DEFAULT_PROTECTED_APP")
                raise DeniedByDefaultError(
                    f"DENIED BY DEFAULT: Access to protected application '{app_name}' is blocked. "
                    "Access requires an explicit grant naming the application AND secondary human confirmation."
                )

        # 2b. Install / uninstall always requires explicit human approval
        if action_type in {"install", "uninstall", "package_install", "package_remove", "app_install", "app_uninstall"}:
            if not (command_payload.get("human_explicit_confirmation") is True or command_payload.get("human_confirmed") is True):
                self._record_command_event(GrantEventType.COMMAND_DENIED, command_payload, "INSTALL_UNINSTALL_APPROVAL_REQUIRED")
                raise OutOfGrantError(
                    f"Action '{action_type}' (install/uninstall) requires explicit human approval."
                )

        # 3. Local Grant Matching (app, action_class, allowed_folders, allowed_domains)
        import urllib.parse
        target_folder = (
            command_payload.get("target_folder")
            or command_payload.get("folder")
            or command_payload.get("path")
            or command_payload.get("file_path")
            or command_payload.get("cwd")
            or command_payload.get("working_dir")
        )
        folder_required = action_type in {"read_file", "write_file", "open_file", "delete_file", "list_dir", "upload", "download", "copy_file", "move_file"}
        raw_domain = str(command_payload.get("target_domain") or command_payload.get("domain") or "").lower().strip()
        if not raw_domain and (command_payload.get("url") or command_payload.get("href")):
            parsed_u = urllib.parse.urlparse(str(command_payload.get("url") or command_payload.get("href")))
            raw_domain = str(parsed_u.hostname or "").lower().strip()
        domain_required = action_type in {"navigate", "browse", "http_request", "fetch"}

        matching_grant: Optional[HostGrantRecord] = None
        for grant in self._local_grants.values():
            if grant.status == "ACTIVE" and grant.valid_from <= now < grant.valid_until:
                allowed_apps_lower = [a.lower() for a in grant.allowed_apps]
                if not ("*" in grant.allowed_apps or app_name in allowed_apps_lower or app_base in allowed_apps_lower):
                    continue
                if grant.allowed_actions and "*" not in grant.allowed_actions and action_class not in grant.allowed_actions:
                    continue
                if grant.allowed_folders and "*" not in grant.allowed_folders:
                    if target_folder:
                        norm_target = os.path.realpath(str(target_folder))
                        folder_ok = any(
                            os.path.commonpath([norm_target, os.path.realpath(af)]) == os.path.realpath(af)
                            for af in grant.allowed_folders
                        )
                        if not folder_ok:
                            continue
                    elif folder_required:
                        # Fail closed: scoped folder grants require an explicit target_folder for file ops.
                        continue
                if grant.allowed_domains and "*" not in grant.allowed_domains:
                    if raw_domain:
                        dom_ok = any(
                            raw_domain == d.lower() or raw_domain.endswith("." + d.lower())
                            for d in grant.allowed_domains
                        )
                        if not dom_ok:
                            continue
                    elif domain_required:
                        # Fail closed: scoped domain grants require an explicit domain for web/network ops.
                        continue
                matching_grant = grant
                break

        if not matching_grant:
            self._record_command_event(GrantEventType.COMMAND_DENIED, command_payload, "NO_MATCHING_GRANT")
            raise OutOfGrantError(
                f"Action on app '{app_name}' with action '{action_type}' ({action_class}) "
                "is outside any active host grant."
            )

        # 4. Mode-specific Enforcement
        synthetic_input_actions = {"click", "double_click", "type", "keypress", "drag", "mouse_down", "paste"}
        if matching_grant.mode == GrantMode.OBSERVE:
            if action_type in synthetic_input_actions or action_class in {"MODIFY_DATA", "HIGH_RISK"}:
                self._record_command_event(GrantEventType.COMMAND_DENIED, command_payload, "OBSERVE_MODE_INPUT_FORBIDDEN")
                raise OutOfGrantError(
                    f"Host grant mode is OBSERVE. Synthetic input action '{action_type}' is strictly forbidden."
                )

        if matching_grant.mode == GrantMode.CONFIRM_EACH:
            if not command_payload.get("human_confirmed"):
                self._record_command_event(GrantEventType.COMMAND_DENIED, command_payload, "CONFIRM_EACH_UNCONFIRMED")
                raise OutOfGrantError(
                    f"Host grant mode is CONFIRM_EACH. Action '{action_type}' was not confirmed by the human on the host."
                )

        # 5. Dispatch to the real host backend. Test mode may use an explicit
        # simulation, but production must never report a phantom execution.
        is_test = os.environ.get("ZONATA_TEST_MODE") == "1"
        if self.host_executor is not None:
            try:
                backend_result = self.host_executor(dict(command_payload))
            except Exception as exc:
                self._record_command_event(
                    GrantEventType.COMMAND_DENIED, command_payload,
                    f"HOST_EXECUTOR_FAILED: {exc}", matching_grant.grant_id,
                )
                raise HostSecurityViolation(f"Host executor failed: {exc}") from exc
            if not isinstance(backend_result, dict) or backend_result.get("executed") is not True:
                self._record_command_event(
                    GrantEventType.COMMAND_DENIED, command_payload,
                    "HOST_EXECUTOR_DID_NOT_EXECUTE", matching_grant.grant_id,
                )
                raise HostSecurityViolation(
                    "Host executor did not confirm execution; refusing to report success."
                )
            executed = True
            simulated = False
            backend_output = backend_result
        elif is_test:
            executed = True
            simulated = True
            backend_output = {"status": "SIMULATED_TEST_EXECUTION"}
        else:
            self._record_command_event(
                GrantEventType.COMMAND_DENIED, command_payload,
                "NO_HOST_EXECUTOR_CONFIGURED", matching_grant.grant_id,
            )
            raise HostSecurityViolation(
                "No host execution backend is configured. The host agent cannot execute "
                "GUI actions without a real OS automation backend."
            )

        self._record_command_event(
            GrantEventType.COMMAND_ALLOWED, command_payload,
            "IN_GRANT_EXECUTED" if not simulated else "IN_GRANT_SIMULATED_TEST_EXECUTION",
            matching_grant.grant_id,
        )
        return {
            "status": "SUCCESS",
            "executed": executed,
            "simulated": simulated,
            "device_id": self.device_id,
            "app_name": app_name,
            "action_type": action_type,
            "mode": matching_grant.mode.value,
            "grant_id": matching_grant.grant_id,
            "backend": backend_output,
            "timestamp": now,
        }

    def _record_command_event(
        self,
        event_type: GrantEventType,
        payload: Dict[str, Any],
        reason: str,
        grant_id: Optional[str] = None,
    ) -> None:
        if not (self.device_id and self.tenant_id):
            return
        now = time.time()
        sql = """
        INSERT INTO grant_events (
            event_id, grant_id, device_id, tenant_id, company_id,
            event_type, details, actor_id, actor_type, timestamp
        ) VALUES (
            :event_id, :grant_id, :device_id, :tenant_id, :company_id,
            :event_type, :details, :actor_id, :actor_type, :timestamp
        )
        """
        try:
            from core.db import tenant_scope
            with tenant_scope(self.tenant_id, self.company_id):
                with db.get_connection() as conn:
                    conn.execute(sql, {
                        "event_id": f"gev_{uuid.uuid4().hex[:12]}",
                        "grant_id": grant_id,
                        "device_id": self.device_id,
                        "tenant_id": self.tenant_id,
                        "company_id": self.company_id or "default",
                        "event_type": event_type.value,
                        "details": json.dumps({"payload": payload, "reason": reason}),
                        "actor_id": self.device_id,
                        "actor_type": "HOST_AGENT",
                        "timestamp": now,
                    })
                    if hasattr(conn, "commit"):
                        conn.commit()
        except Exception as exc:
            logger.warning("Failed to record host grant event (%s) for %s: %s", event_type, self.device_id, exc)
