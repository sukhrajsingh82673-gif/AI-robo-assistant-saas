"""
ZONATA UNIVERSAL AI COMPANY OPERATING SYSTEM
Canonical Central Action Gateway (ZonataActionGateway)
Enforces the mandatory 9-step policy decision gate (OpenCode Step 2C)
and the 20-step execution pipeline across all subsystems.

Guarantees:
  RULE 15: PRINCIPAL SEPARATION (Agents/AI cannot mutate governance)
  RULE 16: MODEL OUTPUT IS A PROPOSAL (Gateway validation mandatory)
  RULE 19: CONSERVATIVE AUTONOMY CEILING (SKELETON/DRAFT packs capped at SUPERVISED)
  RULE 20: PRE-EXECUTION BUDGET RESERVATION (Zero float, concurrency locked)
"""

import time
import json
import logging
import threading
import uuid
from typing import Dict, Any, Optional, Tuple, Callable, List

_ACTIVE_EXEC_CTX = threading.local()

from core.action_envelope import ActionEnvelope, RiskClass
from core.evidence_service import evidence_service
from core.distributed_coordination import coordination
from core.database_engine import engine, WorkloadType
from core.db import db, tenant_scope

from core.authority.types import (
    ActionClass,
    RESERVED_ACTION_CLASSES,
    PrincipalType,
    GOVERNED_PRINCIPAL_TYPES,
    AutonomyLevel,
    PolicyDecisionResult,
)
from core.authority.profiles import authority_profile_manager
from core.authority.delegation import delegation_manager
from core.authority.approvals import approvals_manager, compute_payload_digest
from core.authority.constitution import constitution_manager
from core.authority.autonomy import compute_effective_autonomy
from core.authority.budget_guard import spend_budget_guard

logger = logging.getLogger("zonata.gateway")


class ActionGatewayRejection(Exception):
    """Raised when an action violates policy, authority, or validation gates."""
    def __init__(self, step: int, rule: str, message: str):
        self.step = step
        self.rule = rule
        self.message = message
        super().__init__(f"Action rejected at Step {step} [{rule}]: {message}")


class OutcomeStatus:
    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    VERIFIED = "VERIFIED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    FAILED = "FAILED"
    COMPENSATED = "COMPENSATED"


class ZonataActionGateway:
    """
    Central Action Gateway enforcing the canonical 9-step policy decision order
    and 20-step execution boundary.
    """
    def __init__(self):
        self._subsystem_executors: Dict[str, Callable[[ActionEnvelope, Optional[str]], Dict[str, Any]]] = {}

    def register_subsystem_executor(self, prefix: str, executor_fn: Callable[[ActionEnvelope, Optional[str]], Dict[str, Any]]):
        """Register adapter executor for specific capability prefixes (e.g. 'nango.', 'mcp.', 'browser.')."""
        self._subsystem_executors[prefix] = executor_fn

    @staticmethod
    def _extract_grant_id(envelope: ActionEnvelope) -> Optional[str]:
        raw_contract = str(envelope.authorization_contract_id or "").strip()
        if raw_contract and not raw_contract.startswith("auth_contract_"):
            return raw_contract
        param_grant = (envelope.parameters or {}).get("grant_id")
        return str(param_grant).strip() if param_grant else None

    @staticmethod
    def _is_verified_owner_saas_checkout(envelope: ActionEnvelope) -> bool:
        governed_types = {p.value for p in GOVERNED_PRINCIPAL_TYPES}
        if (envelope.principal_type or PrincipalType.AGENT.value) in governed_types:
            return False
        if envelope.workflow_id != "saas_billing":
            return False
        if str(envelope.target or "") not in (
            "stripe:/customers",
            "stripe:/checkout/sessions",
            "razorpay:/customers",
            "razorpay:/orders",
        ):
            return False
        pid = envelope.principal_id or envelope.agent_id
        try:
            with db.get_connection() as conn:
                try:
                    row = conn.execute(
                        "SELECT role, principal_type FROM users WHERE user_id = ? AND tenant_id = ?",
                        (pid, envelope.tenant_id),
                    ).fetchone()
                    if not row:
                        return False
                    return str(row[0] or "").upper() == "OWNER" and str(row[1] or "HUMAN").upper() not in governed_types
                except Exception:
                    row = conn.execute(
                        "SELECT role FROM users WHERE user_id = ? AND tenant_id = ?",
                        (pid, envelope.tenant_id),
                    ).fetchone()
                    return bool(row and str(row[0] or "").upper() == "OWNER")
        except Exception:
            return False

    def _consume_single_use_authorizations(self, envelope: ActionEnvelope) -> None:
        """Atomically consume approval_id and grant_id before any external side effect fires.

        Ensures one approval = one action and one grant = one action even under parallel races.
        """
        act_class = envelope.action_class or ActionClass.READ_INTERNAL.value
        principal_id = envelope.principal_id or envelope.agent_id
        grant_id = self._extract_grant_id(envelope)

        if envelope.approval_id:
            ok, code, msg = approvals_manager.consume_approval(
                envelope.approval_id,
                envelope.tenant_id,
                envelope.company_id,
                envelope.action_id,
                envelope.parameters or {},
                act_class,
                principal_id=principal_id,
            )
            if not ok:
                raise ActionGatewayRejection(8, code, msg)

        if grant_id:
            from core.authority.grants import authority_gateway
            g_ok, g_code = authority_gateway.consume_grant(
                grant_id,
                tenant_id=envelope.tenant_id,
                identity_id=principal_id,
                operation=act_class,
                resource=str(envelope.target or ""),
                action_id=envelope.action_id,
            )
            if not g_ok:
                raise ActionGatewayRejection(
                    8, g_code, f"AuthorityGateway grant '{grant_id}' rejected: {g_code}"
                )

    def execute_governed_operation(
        self,
        envelope: ActionEnvelope,
        executor_fn: Callable[[], Any],
    ) -> Any:
        """Run the 9-step gate, reserve budget, atomically consume approval & grant, execute once, and settle.

        Designed for real outbound adapters (Stripe, Razorpay, GitHub) so every execution
        enforces single-use approvals/grants and real budget reduction under parallel races.
        """
        with tenant_scope(envelope.tenant_id, envelope.company_id):
            # Avoid double-consuming single-use approval/grant when a governed outer call
            # (e.g. ZonataAgentRuntime / ADK / LangGraph / Temporal / EmailSendTool) invokes
            # an inner governed helper (e.g. LedgerKernel.post_journal_entry) on the same thread.
            # INVARIANT:
            # 1. ALWAYS re-check kill switches and Owner "OFF" switch on EVERY nested call.
            # 2. Share a mutable single-handoff state across the outer execution:
            #    - at most ONE depth-1 handoff (matching idempotency_key or target),
            #    - at most ONE depth-2 handoff (matching target ONLY, e.g. tool -> kernel).
            #    Any second/sibling call falls through to normal full gate evaluation where
            #    single-use approval & grant are already consumed (never sends twice).
            active_ctx = getattr(_ACTIVE_EXEC_CTX, "current", None)
            _cur_cls = envelope.action_class or ActionClass.READ_INTERNAL.value
            _cur_idem = envelope.idempotency_key or ""
            _cur_target = str(envelope.target or "")
            if (
                active_ctx
                and active_ctx["tenant_id"] == envelope.tenant_id
                and active_ctx["company_id"] == envelope.company_id
                and active_ctx["action_class"] == _cur_cls
                and active_ctx["depth"] < 2
            ):
                _idem_match = bool(_cur_idem and active_ctx["idempotency_key"] and _cur_idem == active_ctx["idempotency_key"])
                _target_match = bool(_cur_target and active_ctx["target"] and _cur_target == active_ctx["target"])
                _state = active_ctx["state"]
                _allow_handoff = False
                _slot_key = ""
                if active_ctx["depth"] == 0 and (_idem_match or _target_match) and not _state["depth1_used"]:
                    _allow_handoff = True
                    _slot_key = "depth1_used"
                elif active_ctx["depth"] == 1 and _target_match and not _state["depth2_used"]:
                    _allow_handoff = True
                    _slot_key = "depth2_used"
                if _allow_handoff:
                    # 1. Re-check kill switches before allowing ANY nested effect.
                    ks_hit = self._check_kill_switches(envelope)
                    if ks_hit:
                        raise ActionGatewayRejection(1, ks_hit[0], ks_hit[1])
                    # 2. Re-check Owner "OFF" switch before allowing ANY nested effect (fail closed on lookup errors).
                    try:
                        from core.authority.autonomy_ladder_v2 import action_autonomy_registry
                        if action_autonomy_registry.is_action_off(envelope.tenant_id, envelope.company_id, _cur_cls):
                            raise ActionGatewayRejection(
                                1,
                                "ACTION_TYPE_OFF",
                                f"Action type '{_cur_cls}' is switched OFF by the owner.",
                            )
                    except ActionGatewayRejection:
                        raise
                    except Exception as exc:
                        raise ActionGatewayRejection(
                            1,
                            "PERMISSION_STATE_UNAVAILABLE",
                            f"Unable to verify owner permission state for '{_cur_cls}': {exc}",
                        )
                    _state[_slot_key] = True
                    _child_ctx = {
                        "tenant_id": envelope.tenant_id,
                        "company_id": envelope.company_id,
                        "action_class": _cur_cls,
                        "idempotency_key": _cur_idem or active_ctx["idempotency_key"],
                        "target": _cur_target or active_ctx["target"],
                        "depth": active_ctx["depth"] + 1,
                        "state": _state,
                    }
                    _ACTIVE_EXEC_CTX.current = _child_ctx
                    try:
                        return executor_fn()
                    finally:
                        _ACTIVE_EXEC_CTX.current = active_ctx

            gate_result = self._evaluate_decision_gate(envelope)
            if not gate_result.allowed:
                raise ActionGatewayRejection(
                    gate_result.step_number, gate_result.rule_id, gate_result.reason
                )

            idemp_registered_key: Optional[str] = None
            if envelope.idempotency_key:
                _ik = f"{envelope.tenant_id}:{envelope.idempotency_key}"
                registered = coordination.set_idempotency_key(
                    _ik,
                    envelope.parameters_hash or envelope.action_id,
                    ttl_seconds=86400.0,
                )
                if not registered:
                    raise ActionGatewayRejection(
                        14, "DUPLICATE_ACTION",
                        f"Duplicate action suppressed for idempotency key '{envelope.idempotency_key}'.",
                    )
                idemp_registered_key = _ik

            spend_amount_cents = self._spend_amount_minor_units(envelope)
            budget_category = self._budget_category(envelope)
            is_owner_checkout = self._is_verified_owner_saas_checkout(envelope)
            budget_reserved = False
            if spend_amount_cents > 0 and not is_owner_checkout:
                budget_reserved = spend_budget_guard.reserve(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )
                if not budget_reserved:
                    if idemp_registered_key:
                        coordination.delete_idempotency_key(idemp_registered_key)
                    raise ActionGatewayRejection(
                        6, "BUDGET_EXHAUSTED",
                        f"Unable to reserve {spend_amount_cents} minor units in '{budget_category}'.",
                    )

            # Atomic single-use authorization: either consume approval+grant OR consume 1 routine daily slot.
            try:
                grant_id = self._extract_grant_id(envelope)
                act_cls_str = envelope.action_class or ActionClass.READ_INTERNAL.value
                ptype_str = envelope.principal_type or PrincipalType.AGENT.value
                if envelope.approval_id or grant_id:
                    self._consume_single_use_authorizations(envelope)
                elif (
                    ptype_str in {p.value for p in GOVERNED_PRINCIPAL_TYPES}
                    and act_cls_str != ActionClass.READ_INTERNAL.value
                ):
                    from core.authority.autonomy_ladder_v2 import (
                        ALWAYS_ASK_CLASSES,
                        DEFAULT_ALONE_CLASSES,
                        action_autonomy_registry,
                    )
                    if act_cls_str in ALWAYS_ASK_CLASSES:
                        raise ActionGatewayRejection(8, "MISSING_AUTHORITY_GRANT", f"'{act_cls_str}' always requires owner approval.")
                    if act_cls_str not in DEFAULT_ALONE_CLASSES:
                        ok_d, code_d = action_autonomy_registry.try_consume_daily_allowance(
                            envelope.tenant_id, envelope.company_id, act_cls_str
                        )
                        if not ok_d:
                            raise ActionGatewayRejection(8, code_d, f"Daily routine permission denied for '{act_cls_str}': {code_d}")
            except Exception:
                if budget_reserved:
                    spend_budget_guard.release(
                        envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                    )
                if idemp_registered_key:
                    coordination.delete_idempotency_key(idemp_registered_key)
                raise

            # Once execution starts, approval & grant stay consumed so retries can never double-pay.
            prev_ctx = getattr(_ACTIVE_EXEC_CTX, "current", None)
            _ACTIVE_EXEC_CTX.current = {
                "tenant_id": envelope.tenant_id,
                "company_id": envelope.company_id,
                "action_class": envelope.action_class or ActionClass.READ_INTERNAL.value,
                "idempotency_key": envelope.idempotency_key or "",
                "target": str(envelope.target or ""),
                "depth": 0,
                "state": {"depth1_used": False, "depth2_used": False},
            }
            try:
                result = executor_fn()
            except Exception as exc:
                if budget_reserved:
                    # Only release on definitive client rejection (4xx); keep reserved on unknown/5xx/network failure.
                    is_definitive = getattr(exc, "definitive_failure", False)
                    if is_definitive:
                        spend_budget_guard.release(
                            envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                        )
                try:
                    evidence_service.record_event(
                        tenant_id=envelope.tenant_id,
                        company_id=envelope.company_id,
                        event_type=f"ACTION_EXECUTION_FAILED:{envelope.target}",
                        payload={
                            "action_id": envelope.action_id,
                            "action_class": envelope.action_class,
                            "error": str(exc)[:300],
                        },
                        agent_id=envelope.principal_id or envelope.agent_id,
                        action_id=envelope.action_id,
                        verification_state="FAILED",
                    )
                except Exception:
                    pass
                raise
            finally:
                _ACTIVE_EXEC_CTX.current = prev_ctx

            if budget_reserved:
                spend_budget_guard.settle(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )
                authority_profile_manager.record_spend(
                    envelope.tenant_id, envelope.company_id,
                    envelope.principal_id or envelope.agent_id,
                    spend_amount_cents,
                )
            elif spend_amount_cents > 0 and is_owner_checkout:
                authority_profile_manager.record_spend(
                    envelope.tenant_id, envelope.company_id,
                    envelope.principal_id or envelope.agent_id,
                    spend_amount_cents,
                )

            try:
                evidence_service.record_event(
                    tenant_id=envelope.tenant_id,
                    company_id=envelope.company_id,
                    event_type=f"ACTION_EXECUTION_VERIFIED:{envelope.target}",
                    payload={
                        "action_id": envelope.action_id,
                        "action_class": envelope.action_class,
                        "spend_amount_minor_units": spend_amount_cents,
                        "approval_id": envelope.approval_id,
                        "grant_consumed": bool(self._extract_grant_id(envelope)),
                    },
                    agent_id=envelope.principal_id or envelope.agent_id,
                    action_id=envelope.action_id,
                    verification_state="VERIFIED",
                )
            except Exception:
                pass

            return result

    @staticmethod
    def _spend_amount_minor_units(envelope: ActionEnvelope) -> int:
        amount = envelope.spend_amount_minor_units or (
            envelope.parameters.get("amount_minor_units", 0) if envelope.parameters else 0
        )
        if amount == 0 and envelope.parameters and "amount_usd" in envelope.parameters:
            from decimal import Decimal
            amount = int(Decimal(str(envelope.parameters["amount_usd"])) * 100)
        return int(amount or 0)

    @staticmethod
    def _budget_category(envelope: ActionEnvelope) -> str:
        return (envelope.parameters.get("budget_category") if envelope.parameters else None) or "OPERATING"

    # =========================================================================
    # CANONICAL 9-STEP POLICY DECISION GATE (OpenCode Step 2C)
    # =========================================================================

    def evaluate_decision_gate(self, envelope: ActionEnvelope) -> PolicyDecisionResult:
        with tenant_scope(envelope.tenant_id, envelope.company_id):
            return self._evaluate_decision_gate(envelope)

    def _check_kill_switches(self, envelope: ActionEnvelope) -> Optional[Tuple[str, str]]:
        """Evaluate active kill switches (matrix + coordination). Returns (rule_id, reason) if halted, else None."""
        ks_params = envelope.parameters or {}
        ks_session_id = str(ks_params.get("session_id") or "")
        ks_execution_id = str(ks_params.get("execution_id") or "")
        ks_domain = str(ks_params.get("domain") or "")
        ks_tool_id = str(ks_params.get("tool_id") or envelope.capability_id or "")
        ks_integration_id = str(ks_params.get("integration_id") or "")
        if not ks_integration_id and envelope.target and ":" in str(envelope.target):
            _tgt_prefix = str(envelope.target).split(":", 1)[0].strip().lower()
            if _tgt_prefix and _tgt_prefix not in ("http", "https", "file"):
                ks_integration_id = _tgt_prefix
        _is_fin = 1 if (
            self._spend_amount_minor_units(envelope) > 0
            or (envelope.action_class or "") in ("COMMIT_SPEND", "POST_LEDGER", "FINANCIAL_TRANSFER")
        ) else 0
        _is_bt = 1 if (envelope.action_class or "").startswith(("BROWSER", "TERMINAL", "HOST")) else 0
        _is_ec = 1 if (envelope.action_class or "") in ("SEND_EXTERNAL", "SEND_EXTERNAL_MESSAGE", "EXTERNAL_COMMUNICATION") else 0
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                try:
                    cur.execute(
                        """
                        SELECT level, target_id, reason FROM enterprise_killswitch_matrix
                        WHERE is_active = 1
                          AND (level IN ('GLOBAL', 'PLATFORM') OR tenant_id = ? OR tenant_id = '*')
                          AND (
                            (level IN ('GLOBAL', 'PLATFORM')) OR
                            (level = 'TENANT' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'COMPANY' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'AGENT' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'EMPLOYEE' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'MISSION' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'INTEGRATION' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'MODEL_PROVIDER' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'FINANCE' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'BROWSER_TERMINAL' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'EXTERNAL_COMMUNICATION' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'SESSION' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'EXECUTION' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'DOMAIN' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'TOOL' AND ? <> '' AND (target_id = ? OR target_id = '*'))
                        )
                        LIMIT 1
                        """,
                        (
                            envelope.tenant_id,
                            envelope.tenant_id,
                            envelope.company_id,
                            envelope.agent_id,
                            envelope.principal_id or envelope.agent_id,
                            ks_params.get("mission_id") or envelope.mission_id or "",
                            ks_integration_id,
                            ks_params.get("model_provider") or "",
                            _is_fin, envelope.tenant_id, envelope.company_id,
                            _is_bt, envelope.tenant_id, envelope.company_id,
                            _is_ec, envelope.tenant_id, envelope.company_id,
                            ks_session_id, ks_session_id,
                            ks_execution_id, ks_execution_id,
                            ks_domain, ks_domain,
                            ks_tool_id, ks_tool_id,
                        ),
                    )
                except Exception as col_exc:
                    if "tenant_id" not in str(col_exc).lower():
                        raise
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    cur.execute(
                        """
                        SELECT level, target_id, reason FROM enterprise_killswitch_matrix
                        WHERE is_active = 1 AND (
                            (level IN ('GLOBAL', 'PLATFORM')) OR
                            (level = 'TENANT' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'COMPANY' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'AGENT' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'EMPLOYEE' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'MISSION' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'INTEGRATION' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'MODEL_PROVIDER' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'FINANCE' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'BROWSER_TERMINAL' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'EXTERNAL_COMMUNICATION' AND ? = 1 AND (target_id = ? OR target_id = ? OR target_id = '*')) OR
                            (level = 'SESSION' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'EXECUTION' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'DOMAIN' AND ? <> '' AND (target_id = ? OR target_id = '*')) OR
                            (level = 'TOOL' AND ? <> '' AND (target_id = ? OR target_id = '*'))
                        )
                        LIMIT 1
                        """,
                        (
                            envelope.tenant_id,
                            envelope.company_id,
                            envelope.agent_id,
                            envelope.principal_id or envelope.agent_id,
                            ks_params.get("mission_id") or envelope.mission_id or "",
                            ks_integration_id,
                            ks_params.get("model_provider") or "",
                            _is_fin, envelope.tenant_id, envelope.company_id,
                            _is_bt, envelope.tenant_id, envelope.company_id,
                            _is_ec, envelope.tenant_id, envelope.company_id,
                            ks_session_id, ks_session_id,
                            ks_execution_id, ks_execution_id,
                            ks_domain, ks_domain,
                            ks_tool_id, ks_tool_id,
                        ),
                    )
                ks_row = cur.fetchone()
                if ks_row:
                    level, target, reason = ks_row
                    return (
                        "KILL_SWITCH_ACTIVE",
                        f"Execution halted by active {level} kill switch on '{target}': {reason}",
                    )
        except Exception as e:
            if "no such table" not in str(e).lower():
                return ("KILL_SWITCH_UNAVAILABLE", f"Unable to evaluate kill switch state: {e}")

        killed, reason = coordination.is_killed("AGENT", envelope.agent_id)
        if killed:
            return ("KILL_SWITCH_ACTIVE", f"Agent execution killed by coordination coordinator: {reason}")
        return None

    def _evaluate_decision_gate(self, envelope: ActionEnvelope) -> PolicyDecisionResult:
        """
        Evaluates the fixed 9-step policy decision order.
        First denial wins. Every decision is stored as a PolicyDecision and sealed in evidence.

        Order:
          Step 1: Kill switch (+ Owner OFF switch for ALL action types incl. READ/DRAFT/DOCUMENT)
          Step 2: Company and tenant status
          Step 3: Capability truth table and reserved classes
          Step 4: Principal type rules (Rule 15 principal separation; agents never call employees)
          Step 5: Authority profile (G1-G9 semantics, single spend, hire, sops, constitution, autonomy ceiling)
          Step 6: Budget reservation (Rule 20, concurrency-safe spend check)
          Step 7: Segregation of duties (requester != maker != approver, self-approval blocked)
          Step 8: Approval requirement (payload SHA-256 digest binding, timeouts, AI approver block)
          Step 9: Rate limit throttle
        """
        decision_id = f"dec_{uuid.uuid4().hex[:16]}"
        now = time.time()
        steps_path: List[Dict[str, Any]] = []

        # ---------------------------------------------------------------------
        # Step 1: Kill switch check
        # ---------------------------------------------------------------------
        ks_hit = self._check_kill_switches(envelope)
        if ks_hit:
            return self._record_and_reject(
                decision_id, envelope, step=1, rule_id=ks_hit[0],
                reason=ks_hit[1], steps_path=steps_path,
            )

        # Step 1b: Owner "Off" switch blocks EVERY action type (including READ_INTERNAL,
        # CREATE_DOCUMENT, DRAFT, and even requests carrying an approval_id or grant_id).
        _gate_cls = envelope.action_class or ActionClass.READ_INTERNAL.value
        try:
            from core.authority.autonomy_ladder_v2 import action_autonomy_registry
            if action_autonomy_registry.is_action_off(envelope.tenant_id, envelope.company_id, _gate_cls):
                return self._record_and_reject(
                    decision_id, envelope, step=1, rule_id="ACTION_TYPE_OFF",
                    reason=f"Action type '{_gate_cls}' is switched OFF by the owner.",
                    steps_path=steps_path,
                )
        except Exception as e:
            if "no such table" not in str(e).lower():
                return self._record_and_reject(
                    decision_id, envelope, step=1, rule_id="PERMISSION_STATE_UNAVAILABLE",
                    reason=f"Unable to verify Owner permission state for '{_gate_cls}': {e}",
                    steps_path=steps_path,
                )

        steps_path.append({"step": 1, "gate": "KILL_SWITCH", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 2: Company and tenant status
        # ---------------------------------------------------------------------
        if not envelope.company_id:
            return self._record_and_reject(
                decision_id, envelope, step=2, rule_id="MISSING_COMPANY",
                reason="Company context must be specified", steps_path=steps_path
            )
        if not envelope.tenant_id or envelope.tenant_id == "default":
            return self._record_and_reject(
                decision_id, envelope, step=2, rule_id="INVALID_TENANT",
                reason="Unauthenticated or default tenant rejected", steps_path=steps_path
            )

        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT status FROM companies WHERE company_id = ? AND tenant_id = ?",
                    (envelope.company_id, envelope.tenant_id),
                )
                comp_row = cur.fetchone()
                if comp_row:
                    comp_status = str(comp_row[0]).upper()
                    if comp_status in ("SUSPENDED", "INACTIVE", "KILLED", "DELETED"):
                        return self._record_and_reject(
                            decision_id, envelope, step=2, rule_id="COMPANY_SUSPENDED",
                            reason=f"Company '{envelope.company_id}' status is '{comp_status}'. All operations suspended.",
                            steps_path=steps_path,
                        )

                cur.execute("SELECT status FROM tenants WHERE tenant_id = ?", (envelope.tenant_id,))
                t_row = cur.fetchone()
                if t_row:
                    t_status = str(t_row[0]).upper()
                    if t_status in ("SUSPENDED", "INACTIVE", "KILLED", "DELETED"):
                        return self._record_and_reject(
                            decision_id, envelope, step=2, rule_id="TENANT_INACTIVE",
                            reason=f"Tenant '{envelope.tenant_id}' is suspended/inactive.",
                            steps_path=steps_path,
                        )
        except Exception as e:
            if "no such table" not in str(e).lower():
                return self._record_and_reject(
                    decision_id, envelope, step=2, rule_id="COMPANY_STATUS_UNAVAILABLE",
                    reason=f"Unable to verify company/tenant status: {e}",
                    steps_path=steps_path,
                )

        steps_path.append({"step": 2, "gate": "COMPANY_STATUS", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 3: Capability truth table and reserved classes
        # ---------------------------------------------------------------------
        act_class = envelope.action_class or ActionClass.READ_INTERNAL.value
        if act_class in [c.value for c in RESERVED_ACTION_CLASSES] or act_class in (
            "INSTALL_SOFTWARE", "DESKTOP_CONTROL", "BROWSER_SUBMIT"
        ):
            return self._record_and_reject(
                decision_id, envelope, step=3, rule_id="NOT_IMPLEMENTED",
                reason=f"Reserved action class '{act_class}' is NOT_IMPLEMENTED until Step 3",
                steps_path=steps_path,
            )

        if envelope.capability_id:
            try:
                from core.ports import capability_truth_table
                cap_status = capability_truth_table.get_status(envelope.capability_id)
                if cap_status in ("NOT_CONFIGURED", "NOT_IMPLEMENTED"):
                    return self._record_and_reject(
                        decision_id, envelope, step=3, rule_id="CAPABILITY_NOT_LIVE",
                        reason=f"Capability '{envelope.capability_id}' status is '{cap_status}' (not live)",
                        steps_path=steps_path,
                    )
            except Exception as e:
                return self._record_and_reject(
                    decision_id, envelope, step=3, rule_id="CAPABILITY_TRUTH_UNAVAILABLE",
                    reason=f"Unable to verify capability truth for '{envelope.capability_id}': {e}",
                    steps_path=steps_path,
                )

        steps_path.append({"step": 3, "gate": "CAPABILITY_TRUTH", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 4: Principal type rules (Rule 15 & Agents never call employees)
        # ---------------------------------------------------------------------
        principal_type = envelope.principal_type or PrincipalType.AGENT.value
        governed_types = [p.value for p in GOVERNED_PRINCIPAL_TYPES]
        params_str = json.dumps(envelope.parameters or {}).lower()
        target_lower = (envelope.target or "").lower()

        governance_keywords = [
            "authority_profile", "grade_authority", "llm_budget", "enterprise_budget",
            "policy_decision", "model_policy", "company_constitution", "constitution",
            "installed_industry_pack", "pack_review_status", "action_approval",
            "authority_delegation", "delegation", "killswitch", "enterprise_killswitch",
            "positions", "position_assignments", "reporting_lines", "board_principals", "org_structure",
        ]

        # Check if caller principal is an agent/AI attempting to write governance resources
        if principal_type in governed_types:
            is_governance_mutation = any(k in target_lower or k in params_str for k in governance_keywords) or (
                act_class in (ActionClass.CHANGE_PERMISSION.value, ActionClass.WRITE_INTERNAL.value)
                and any(k in target_lower for k in governance_keywords)
            )
            if is_governance_mutation:
                return self._record_and_reject(
                    decision_id, envelope, step=4, rule_id="PRINCIPAL_WRITES_GOVERNANCE_BLOCKED",
                    reason=f"Rule 15 Violation: Principal type '{principal_type}' is prohibited from writing authority profiles, budgets, policies, constitutions, approvals, delegations, or kill switches",
                    steps_path=steps_path,
                )

        # Agent calling employee rule
        if principal_type == PrincipalType.AGENT.value:
            if envelope.target_principal_type in (PrincipalType.AI_EMPLOYEE.value, PrincipalType.HUMAN.value):
                return self._record_and_reject(
                    decision_id, envelope, step=4, rule_id="AGENT_CANNOT_CALL_EMPLOYEE",
                    reason=f"Rule Violation: Agent principal '{envelope.principal_id}' cannot command or delegate to employee '{envelope.target_principal_id}'",
                    steps_path=steps_path,
                )
            if "employee" in target_lower or "call_employee" in (envelope.intent or "").lower():
                return self._record_and_reject(
                    decision_id, envelope, step=4, rule_id="AGENT_CANNOT_CALL_EMPLOYEE",
                    reason="Rule Violation: Agent principal is prohibited from invoking or tasking employees",
                    steps_path=steps_path,
                )

        steps_path.append({"step": 4, "gate": "PRINCIPAL_RULES", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 5: Authority profile enforcement (G1-G9, constitution, autonomy)
        # ---------------------------------------------------------------------
        # 1. Constitution prohibitions
        const_violation = constitution_manager.evaluate_action_against_constitution(
            envelope.tenant_id, envelope.company_id, envelope.capability_id or envelope.intent or "", envelope.parameters
        )
        if const_violation:
            return self._record_and_reject(
                decision_id, envelope, step=5, rule_id="CONSTITUTION_PROHIBITED_ACTION",
                reason=const_violation, steps_path=steps_path
            )

        # 2. Autonomy ceiling (Rule 19)
        if envelope.is_autonomous:
            emp_target = envelope.principal_id if (envelope.principal_type == PrincipalType.AI_EMPLOYEE.value) else None
            effective_autonomy = compute_effective_autonomy(
                envelope.tenant_id, envelope.company_id, emp_target
            )
            if effective_autonomy in (AutonomyLevel.SHADOW, AutonomyLevel.SUPERVISED):
                return self._record_and_reject(
                    decision_id, envelope, step=5, rule_id="AUTONOMY_CEILING_EXCEEDED",
                    reason=f"Company autonomy ceiling is '{effective_autonomy.value}': autonomous execution not permitted without human approval",
                    steps_path=steps_path,
                )

        # 3. Resolve server-side user roles (never trust caller params or unverified principal_type)
        principal_id = envelope.principal_id or envelope.agent_id
        server_roles: List[str] = []
        server_depts: List[str] = []
        server_user_ptype = ""
        if principal_type not in governed_types:
            try:
                with db.get_connection() as conn:
                    urow = conn.execute(
                        "SELECT role, principal_type FROM users WHERE user_id = ? AND tenant_id = ?",
                        (principal_id, envelope.tenant_id),
                    ).fetchone()
                    if urow and urow[0]:
                        server_roles = [str(urow[0]).upper()]
                        server_user_ptype = str(urow[1] or "HUMAN").upper()
            except Exception:
                try:
                    with db.get_connection() as conn:
                        urow = conn.execute(
                            "SELECT role FROM users WHERE user_id = ? AND tenant_id = ?",
                            (principal_id, envelope.tenant_id),
                        ).fetchone()
                        if urow and urow[0]:
                            server_roles = [str(urow[0]).upper()]
                            server_user_ptype = "HUMAN"
                except Exception:
                    server_roles = []
        else:
            try:
                with db.get_connection() as conn:
                    erow = conn.execute(
                        "SELECT department FROM ai_employees WHERE employee_id = ? AND tenant_id = ?",
                        (principal_id, envelope.tenant_id),
                    ).fetchone()
                    if erow and erow[0]:
                        server_depts = [str(erow[0]).lower()]
            except Exception:
                server_depts = []

        verified_human_owner = (
            principal_type not in governed_types
            and server_user_ptype not in governed_types
            and "OWNER" in server_roles
        )
        is_owner_saas_checkout = (
            verified_human_owner
            and envelope.workflow_id == "saas_billing"
            and str(envelope.target or "") in (
                "stripe:/customers",
                "stripe:/checkout/sessions",
                "razorpay:/customers",
                "razorpay:/orders",
            )
        )

        # 4. Resolve active delegation or profile
        active_del = delegation_manager.get_active_delegation(
            envelope.tenant_id, envelope.company_id, principal_id
        )
        default_grade = envelope.principal_grade or ("G1" if verified_human_owner else None)
        profile = authority_profile_manager.get_profile(
            envelope.tenant_id, envelope.company_id, principal_id, grade=default_grade
        )

        effective_single_limit = profile["single"]
        if active_del:
            del_scope = active_del.get("scope", {})
            if "max_single_spend_usd" in del_scope:
                effective_single_limit = del_scope["max_single_spend_usd"]

        # Spend amount calculation using exact Decimal minor units
        spend_amount_cents = self._spend_amount_minor_units(envelope)
        spend_usd = spend_amount_cents / 100.0

        # Check ledger posting threshold (Step 1 posting policy merged into ActionGateway)
        if act_class == ActionClass.POST_LEDGER.value:
            posting_threshold_cents = 100_000  # $1,000 threshold or profile single limit
            if (spend_amount_cents > posting_threshold_cents or spend_usd > effective_single_limit) and not envelope.approval_id:
                return self._record_and_reject(
                    decision_id, envelope, step=5, rule_id="LEDGER_POSTING_REQUIRES_APPROVAL",
                    reason=f"Ledger posting of ${spend_usd:,.2f} exceeds threshold (${posting_threshold_cents/100:,.2f}) and requires approval through ActionGateway",
                    steps_path=steps_path,
                )

        if spend_usd > effective_single_limit:
            if not envelope.approval_id:
                return self._record_and_reject(
                    decision_id, envelope, step=5, rule_id="AUTHORITY_LIMIT_EXCEEDED",
                    reason=f"Spend amount ${spend_usd:,.2f} exceeds single spend limit ${effective_single_limit:,.2f} for grade {profile['grade']}. Higher tier approval required.",
                    steps_path=steps_path,
                )

        principal_id = envelope.principal_id or envelope.agent_id
        if spend_amount_cents > 0 and not authority_profile_manager.check_monthly_limit(
            envelope.tenant_id, envelope.company_id, principal_id,
            spend_amount_cents, profile.get("monthly"),
        ):
            return self._record_and_reject(
                decision_id, envelope, step=5, rule_id="MONTHLY_LIMIT_EXCEEDED",
                reason=(
                    f"Spend of {spend_amount_cents} minor units would exceed the monthly "
                    f"limit for principal '{principal_id}'."
                ),
                steps_path=steps_path,
            )

        steps_path.append({"step": 5, "gate": "AUTHORITY_PROFILE", "status": "PASSED"})

        # Step 5b: Canonical 6-decision PolicyEngineV2 evaluation (SERVER-SIDE attributes ONLY)
        try:
            from core.policy_engine_v2 import PolicyContext, PolicyDecision, policy_engine_v2

            # 1. Server-side roles & departments already loaded from DB above (never trust envelope.parameters!)

            # 2. Server-side tool risk class derived from authoritative ActionClass
            if act_class in ("DELETE_DATA", "LEGAL_COMMITMENT", "CHANGE_PERMISSION"):
                server_tool_risk = "DESTRUCTIVE"
            elif act_class in ("COMMIT_SPEND", "POST_LEDGER", "FINANCIAL_TRANSFER", "EXTERNAL_API_WRITE", "SEND_EXTERNAL_MESSAGE"):
                server_tool_risk = "HIGH_RISK"
            else:
                server_tool_risk = "LOW_RISK"

            # 3. Server-side external-model flag derived from model_id (never trust caller flag to say local)
            params = envelope.parameters or {}
            model_id_val = str(params.get("model_id") or "")
            server_is_external_model = False
            if model_id_val:
                low_mid = model_id_val.lower()
                server_is_external_model = not low_mid.startswith(("local", "ollama/", "private/", "vpc/"))

            # 4. Server-side data classification (never trust caller to downgrade; unknown target -> INTERNAL,
            #    and external model calls without verified public record default conservatively to RESTRICTED).
            server_data_class = "RESTRICTED" if server_is_external_model else "INTERNAL"
            if act_class in ("COMMIT_SPEND", "POST_LEDGER", "FINANCIAL_TRANSFER", "DELETE_DATA", "CHANGE_PERMISSION"):
                server_data_class = "HIGHLY_RESTRICTED" if server_is_external_model else "RESTRICTED"

            # 5. Server-side remaining budget in USD (monthly_cap is USD, NOT cents!)
            if spend_amount_cents > 0:
                monthly_cap = profile.get("monthly")
                if monthly_cap is not None:
                    spent_minor = authority_profile_manager.get_monthly_spent(
                        envelope.tenant_id, envelope.company_id, principal_id
                    )
                    server_remaining_usd = max(0.0, float(monthly_cap) - (float(spent_minor) / 100.0))
                else:
                    server_remaining_usd = max(0.0, float(effective_single_limit))
            else:
                server_remaining_usd = 0.0

            # 6. Server-side new-capability check from capability_truth_table (not caller param)
            server_is_new_cap = False
            if envelope.capability_id:
                try:
                    from core.ports import capability_truth_table
                    cap_st = capability_truth_table.get_status(envelope.capability_id)
                    server_is_new_cap = str(cap_st or "").upper() in ("SHADOW", "NEW", "EXPERIMENTAL")
                except Exception:
                    server_is_new_cap = True

            # Scan serialized payload values for obvious sensitive markers (server-side defense-in-depth)
            detected_sens: List[str] = []
            serialized_upper = json.dumps(params).upper()
            for marker in ("SSN", "API_KEY", "PRIVATE_KEY", "SECRET", "PASSWORD"):
                if marker in serialized_upper:
                    detected_sens.append(marker)

            p_res = policy_engine_v2.evaluate(PolicyContext(
                requester_id=principal_id,
                requester_type=principal_type,
                requester_roles=server_roles,
                requester_departments=server_depts,
                tenant_id=envelope.tenant_id,
                company_id=envelope.company_id,
                action=act_class,
                intent=str(envelope.intent or act_class),
                mission_id=envelope.mission_id,
                data_classification=server_data_class,
                data_sensitivities=detected_sens or None,
                tool_id=envelope.capability_id or envelope.target,
                tool_risk_class=server_tool_risk,
                model_id=model_id_val or None,
                is_external_model=server_is_external_model,
                is_new_capability=server_is_new_cap,
                requested_spend_usd=spend_usd,
                employee_remaining_budget_usd=server_remaining_usd,
            ))
            if p_res.decision in (
                PolicyDecision.DENY,
                PolicyDecision.SANDBOX_ONLY,
                PolicyDecision.REDACT,
            ):
                return self._record_and_reject(
                    decision_id, envelope, step=5, rule_id=f"POLICY_{p_res.decision}",
                    reason="; ".join(p_res.reasons), steps_path=steps_path,
                )
            if p_res.decision == PolicyDecision.ESCALATE and not envelope.approval_id:
                return self._record_and_reject(
                    decision_id, envelope, step=5, rule_id="POLICY_ESCALATE",
                    reason="; ".join(p_res.reasons), steps_path=steps_path,
                )
            if p_res.decision == PolicyDecision.REQUIRE_APPROVAL and not envelope.approval_id:
                if is_owner_saas_checkout:
                    steps_path.append({
                        "step": 5,
                        "gate": "OWNER_SELF_CHECKOUT_POLICY",
                        "status": "PASSED",
                        "reason": "Server-verified OWNER paying for own tenant SaaS subscription",
                    })
                else:
                    return self._record_and_reject(
                        decision_id, envelope, step=5, rule_id="POLICY_REQUIRE_APPROVAL",
                        reason="; ".join(p_res.reasons), steps_path=steps_path,
                    )
        except Exception as exc:
            return self._record_and_reject(
                decision_id, envelope, step=5, rule_id="POLICY_ENGINE_UNAVAILABLE",
                reason=f"PolicyEngineV2 check failed closed: {type(exc).__name__}: {exc}",
                steps_path=steps_path,
            )

        # ---------------------------------------------------------------------
        # Step 6: Budget availability (Rule 20). Actual reservation happens
        # immediately before execution so rejected actions never consume budget.
        # A server-verified OWNER paying for their own SaaS subscription via
        # /api/billing/checkout does not need a pre-seeded AI operating budget.
        # ---------------------------------------------------------------------
        if spend_amount_cents > 0:
            if is_owner_saas_checkout:
                steps_path.append({"step": 6, "gate": "BUDGET_AVAILABILITY", "status": "SKIPPED_OWNER_SELF_CHECKOUT"})
            else:
                category = self._budget_category(envelope)
                budget_ok = spend_budget_guard.check_available(
                    envelope.tenant_id, envelope.company_id, category, spend_amount_cents
                )
                if not budget_ok:
                    return self._record_and_reject(
                        decision_id, envelope, step=6, rule_id="BUDGET_EXHAUSTED",
                        reason=f"Insufficient budget remaining in category '{category}' for spend of {spend_amount_cents} minor units",
                        steps_path=steps_path,
                    )
                steps_path.append({"step": 6, "gate": "BUDGET_AVAILABILITY", "status": "PASSED"})
        else:
            steps_path.append({"step": 6, "gate": "BUDGET_AVAILABILITY", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 7: Segregation of duties (requester != maker != approver)
        # ---------------------------------------------------------------------
        if envelope.approval_id:
            try:
                with db.get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        "SELECT requester_id, maker_id, approver_id FROM action_approvals WHERE approval_id = ? AND tenant_id = ? AND company_id = ?",
                        (envelope.approval_id, envelope.tenant_id, envelope.company_id),
                    )
                    appr_row = cur.fetchone()
                    if appr_row:
                        req_id, mkr_id, app_id = appr_row
                        principal_match = envelope.principal_id or envelope.agent_id
                        if app_id and (app_id == req_id or app_id == mkr_id or app_id == principal_match):
                            return self._record_and_reject(
                                decision_id, envelope, step=7, rule_id="SELF_APPROVAL_BLOCKED",
                                reason=f"Self-approval strictly refused: Approver '{app_id}' cannot be requester '{req_id}' or maker '{mkr_id}'",
                                steps_path=steps_path,
                            )
            except Exception as e:
                if "no such table" not in str(e).lower():
                    return self._record_and_reject(
                        decision_id, envelope, step=7, rule_id="APPROVAL_LOOKUP_UNAVAILABLE",
                        reason=f"Unable to verify segregation of duties: {e}",
                        steps_path=steps_path,
                    )

        steps_path.append({"step": 7, "gate": "SEGREGATION_OF_DUTIES", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Step 8: Approval requirements (Payload SHA-256 digest binding)
        # ---------------------------------------------------------------------
        if envelope.approval_id:
            valid, rule_code, msg = approvals_manager.verify_approval_for_action(
                envelope.approval_id, envelope.tenant_id, envelope.company_id,
                envelope.parameters or {}, act_class
            )
            if not valid:
                return self._record_and_reject(
                    decision_id, envelope, step=8, rule_id=rule_code,
                    reason=msg, steps_path=steps_path,
                )

        steps_path.append({"step": 8, "gate": "APPROVAL_REQUIREMENT", "status": "PASSED"})

        # Step 8b: Scoped, revocable, non-transferable, single-use AuthorityGateway grant verification.
        # Accept grant_id via dedicated envelope.authorization_contract_id (ignoring legacy
        # auto-generated 'auth_contract_*' labels from ActionEnvelope.create()) or parameters["grant_id"].
        # Governed principals executing ANY side effect (anything other than READ_INTERNAL)
        # MUST present a valid persisted grant unless Owner policy explicitly allows that routine
        # (non-money, non-delete, non-legal, non-access-change) action type with remaining daily quota.
        grant_id = self._extract_grant_id(envelope)
        is_side_effect = act_class != ActionClass.READ_INTERNAL.value
        routine_alone_allowed = False
        routine_deny_code = "MISSING_AUTHORITY_GRANT"
        routine_deny_reason = (
            f"Governed principal '{principal_id}' ({principal_type}) must present a valid "
            f"AuthorityGateway grant for side effect '{act_class}'."
        )
        if principal_type in governed_types and is_side_effect and not grant_id and not envelope.approval_id:
            try:
                from core.authority.autonomy_ladder_v2 import (
                    ALWAYS_ASK_CLASSES,
                    DEFAULT_ALONE_CLASSES,
                    action_autonomy_registry,
                )
                if act_class not in ALWAYS_ASK_CLASSES:
                    if act_class in DEFAULT_ALONE_CLASSES:
                        routine_alone_allowed = True
                    else:
                        pol = action_autonomy_registry.get_policy(envelope.tenant_id, envelope.company_id, act_class)
                        limit = pol.get("daily_limit")
                        if pol.get("enabled") and pol.get("can_run_alone") and limit is not None:
                            if pol.get("used_today", 0) < int(limit):
                                routine_alone_allowed = True
                            else:
                                routine_deny_code = "DAILY_LIMIT_REACHED"
                                routine_deny_reason = (
                                    f"Daily autonomous limit ({limit}) reached for '{act_class}'; "
                                    "owner approval is required to continue today."
                                )
            except Exception:
                routine_alone_allowed = False
        if principal_type in governed_types and is_side_effect and not grant_id and not routine_alone_allowed:
            return self._record_and_reject(
                decision_id, envelope, step=8, rule_id=routine_deny_code,
                reason=routine_deny_reason,
                steps_path=steps_path,
            )
        if grant_id:
            from core.authority.grants import authority_gateway
            g_ok, g_code = authority_gateway.verify_grant(
                str(grant_id),
                tenant_id=envelope.tenant_id,
                identity_id=envelope.principal_id or envelope.agent_id,
                operation=act_class,
                resource=str(envelope.target or ""),
            )
            if not g_ok:
                return self._record_and_reject(
                    decision_id, envelope, step=8, rule_id=g_code,
                    reason=f"AuthorityGateway grant '{grant_id}' rejected: {g_code}",
                    steps_path=steps_path,
                )

        # ---------------------------------------------------------------------
        # Step 9: Rate limit throttle
        # ---------------------------------------------------------------------
        rate_key = f"agent:{envelope.tenant_id}:{envelope.principal_id or envelope.agent_id}"
        allowed, remaining, _ = coordination.check_rate_limit(rate_key, max_requests=100, window_seconds=60.0)
        if not allowed:
            return self._record_and_reject(
                decision_id, envelope, step=9, rule_id="RATE_LIMIT_EXCEEDED",
                reason="Principal rate limit exceeded (100 req/min)",
                steps_path=steps_path,
            )

        steps_path.append({"step": 9, "gate": "RATE_LIMIT", "status": "PASSED"})

        # ---------------------------------------------------------------------
        # Final Outcome: All 9 Steps Passed
        # ---------------------------------------------------------------------
        ev_id = self._record_decision(
            decision_id=decision_id,
            tenant_id=envelope.tenant_id,
            company_id=envelope.company_id,
            action_id=envelope.action_id,
            action_class=act_class,
            principal_id=envelope.principal_id or envelope.agent_id,
            principal_type=principal_type,
            allowed=True,
            step_number=9,
            rule_id="ALLOWED",
            reason="All policy gates satisfied",
            decision_path=steps_path,
            created_at=now,
        )

        return PolicyDecisionResult(
            decision_id=decision_id,
            action_id=envelope.action_id,
            allowed=True,
            step_number=9,
            rule_id="ALLOWED",
            reason="All policy gates satisfied",
            decision_path=steps_path,
            evidence_id=ev_id,
            created_at=now,
        )

    def _record_and_reject(
        self,
        decision_id: str,
        envelope: ActionEnvelope,
        step: int,
        rule_id: str,
        reason: str,
        steps_path: List[Dict[str, Any]],
    ) -> PolicyDecisionResult:
        """Helper to append failure to path, log, record PolicyDecision, seal evidence, and return denied result."""
        steps_path.append({
            "step": step,
            "gate": self._step_name(step),
            "status": "DENIED",
            "rule_id": rule_id,
            "reason": reason,
        })
        now = time.time()
        logger.warning(f"Action rejected at Step {step} [{rule_id}]: {reason}")

        ev_id = self._record_decision(
            decision_id=decision_id,
            tenant_id=envelope.tenant_id,
            company_id=envelope.company_id,
            action_id=envelope.action_id,
            action_class=envelope.action_class or ActionClass.READ_INTERNAL.value,
            principal_id=envelope.principal_id or envelope.agent_id,
            principal_type=envelope.principal_type or PrincipalType.AGENT.value,
            allowed=False,
            step_number=step,
            rule_id=rule_id,
            reason=reason,
            decision_path=steps_path,
            created_at=now,
        )

        return PolicyDecisionResult(
            decision_id=decision_id,
            action_id=envelope.action_id,
            allowed=False,
            step_number=step,
            rule_id=rule_id,
            reason=reason,
            decision_path=steps_path,
            evidence_id=ev_id,
            created_at=now,
        )

    def _step_name(self, step: int) -> str:
        names = {
            1: "KILL_SWITCH",
            2: "COMPANY_STATUS",
            3: "CAPABILITY_TRUTH",
            4: "PRINCIPAL_RULES",
            5: "AUTHORITY_PROFILE",
            6: "BUDGET_RESERVATION",
            7: "SEGREGATION_OF_DUTIES",
            8: "APPROVAL_REQUIREMENT",
            9: "RATE_LIMIT",
        }
        return names.get(step, f"GATE_{step}")

    def _record_decision(
        self,
        decision_id: str,
        tenant_id: str,
        company_id: str,
        action_id: str,
        action_class: str,
        principal_id: str,
        principal_type: str,
        allowed: bool,
        step_number: int,
        rule_id: str,
        reason: str,
        decision_path: List[Dict[str, Any]],
        created_at: float,
    ) -> Optional[str]:
        """Records the PolicyDecision in the database and seals in the evidence ledger."""
        path_json = json.dumps(decision_path)
        try:
            with db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO policy_decisions (
                        decision_id, tenant_id, company_id, action_id, action_class,
                        principal_id, principal_type, allowed, step_number, rule_id,
                        reason, decision_path, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        decision_id, tenant_id, company_id, action_id, action_class,
                        principal_id, principal_type, int(allowed), step_number,
                        rule_id, reason, path_json, created_at
                    ),
                )
                conn.commit()
        except Exception as e:
            err_msg = str(e).lower()
            if allowed and "foreign key" not in err_msg and "no such table" not in err_msg:
                raise ActionGatewayRejection(
                    step_number, "DECISION_RECORD_FAILED",
                    f"Allowed decision could not be persisted: {e}",
                )
            logger.debug(f"Failed to record policy decision: {e}")

        # Seal in evidence ledger
        try:
            ev_receipt = evidence_service.record_event(
                tenant_id=tenant_id,
                company_id=company_id,
                event_type=f"POLICY_DECISION:{rule_id}",
                payload={
                    "decision_id": decision_id,
                    "action_id": action_id,
                    "action_class": action_class,
                    "allowed": allowed,
                    "step_number": step_number,
                    "rule_id": rule_id,
                    "reason": reason,
                    "decision_path": decision_path,
                },
                agent_id=principal_id,
                action_id=action_id,
                verification_state="VERIFIED" if allowed else "REJECTED",
            )
            return ev_receipt.get("event_id")
        except Exception as e:
            if allowed:
                raise ActionGatewayRejection(
                    step_number, "EVIDENCE_SEAL_FAILED",
                    f"Allowed decision could not be sealed in the evidence ledger: {e}",
                )
            return None

    # =========================================================================
    # EXPLAIN ENDPOINT (POST /api/authority/explain)
    # =========================================================================

    def explain_decision(self, tenant_id: str, company_id: str, action_id: str) -> Dict[str, Any]:
        """Returns the complete machine-readable decision path for any past action."""
        with db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT decision_id, action_class, principal_id, principal_type, allowed,
                       step_number, rule_id, reason, decision_path, evidence_id, created_at
                FROM policy_decisions
                WHERE tenant_id = ? AND company_id = ? AND action_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (tenant_id, company_id, action_id),
            )
            row = cur.fetchone()
            if not row:
                return {
                    "action_id": action_id,
                    "found": False,
                    "message": "No policy decision recorded for this action",
                }

            return {
                "action_id": action_id,
                "decision_id": row[0],
                "action_class": row[1],
                "principal_id": row[2],
                "principal_type": row[3],
                "allowed": bool(row[4]),
                "denied_at_step": row[5] if not row[4] else None,
                "rule_id": row[6],
                "reason": row[7],
                "decision_path": json.loads(row[8]) if row[8] else [],
                "evidence_id": row[9],
                "created_at": row[10],
                "found": True,
            }

    # =========================================================================
    # 20-STEP EXECUTION PIPELINE
    # =========================================================================

    def execute_action(self, envelope: ActionEnvelope) -> Dict[str, Any]:
        with tenant_scope(envelope.tenant_id, envelope.company_id):
            return self._execute_action(envelope)

    def _execute_action(self, envelope: ActionEnvelope) -> Dict[str, Any]:
        """
        Execute an ActionEnvelope through the canonical 20-step pipeline.
        Evaluates the mandatory 9-step decision gate before executing mutations.
        """
        # Step 1: Authenticate & Expired Check
        self._step_01_authenticate(envelope)

        # Step 2: Resolve Tenant
        self._step_02_resolve_tenant(envelope)

        # Step 3: Resolve Company
        self._step_03_resolve_company(envelope)

        # Step 4: Resolve Agent
        self._step_04_resolve_agent(envelope)

        # Step 5: Resolve Mission
        self._step_05_resolve_mission(envelope)

        # Step 6: Resolve Capability
        self._step_06_resolve_capability(envelope)

        # Step 7: Validate Target (SSRF & DNS rebinding protection)
        self._step_07_validate_target(envelope)

        # Step 8: Classify Risk
        risk_class = self._step_08_classify_risk(envelope)

        # Step 9: Calculate & Verify Action Hash
        self._step_09_calculate_action_hash(envelope)

        # Step 10-12: Canonical 9-Step Policy Decision Gate (OpenCode Step 2C)
        gate_result = self.evaluate_decision_gate(envelope)
        if not gate_result.allowed:
            raise ActionGatewayRejection(
                gate_result.step_number, gate_result.rule_id, gate_result.reason
            )

        # Step 13: Obtain Credential
        credential = self._step_13_obtain_credential(envelope)

        # Step 14: Enforce Idempotency
        is_duplicate, previous_result = self._step_14_enforce_idempotency(envelope)
        if is_duplicate:
            return previous_result

        # Step 15 (pre-flight): Reserve budget immediately before costed execution.
        spend_amount_cents = self._spend_amount_minor_units(envelope)
        budget_category = self._budget_category(envelope)
        is_owner_checkout = self._is_verified_owner_saas_checkout(envelope)
        budget_reserved = False
        if spend_amount_cents > 0 and not is_owner_checkout:
            budget_reserved = spend_budget_guard.reserve(
                envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
            )
            if not budget_reserved:
                raise ActionGatewayRejection(
                    6, "BUDGET_EXHAUSTED",
                    f"Unable to reserve {spend_amount_cents} minor units in '{budget_category}'.",
                )

        # Step 14b: Atomically consume approval & single-use grant before execution
        try:
            self._consume_single_use_authorizations(envelope)
        except Exception:
            if budget_reserved:
                spend_budget_guard.release(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )
            raise

        try:
            # Step 15: Execute
            raw_result, execution_error = self._step_15_execute(envelope, credential)

            # Step 16: Observe Real-World State
            observation = self._step_16_observe(envelope, raw_result, execution_error)

            # Step 17: Verify Business Reality
            verification_status, confidence = self._step_17_verify(envelope, observation, raw_result)

            # Step 18: Reconcile If Needed
            reconciliation_info = self._step_18_reconcile_if_needed(envelope, verification_status, raw_result)

            # Step 19: Seal Evidence in Distributed Merkle Ledger
            evidence_receipt = self._step_19_seal_evidence(envelope, verification_status, raw_result, observation)

            # Step 20: Return Canonical Business Outcome
            outcome = self._step_20_return_outcome(
                envelope, verification_status, confidence, raw_result,
                observation, reconciliation_info, evidence_receipt,
            )
        except Exception:
            if budget_reserved:
                spend_budget_guard.release(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )
            raise

        if budget_reserved:
            if execution_error is None:
                spend_budget_guard.settle(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )
                authority_profile_manager.record_spend(
                    envelope.tenant_id, envelope.company_id,
                    envelope.principal_id or envelope.agent_id,
                    spend_amount_cents,
                )
            else:
                spend_budget_guard.release(
                    envelope.tenant_id, envelope.company_id, budget_category, spend_amount_cents
                )

        return outcome

    # --- Step Implementations ---

    def _step_01_authenticate(self, envelope: ActionEnvelope):
        if envelope.is_expired():
            raise ActionGatewayRejection(1, "EXPIRED_ACTION", "Action deadline has elapsed.")
        killed, reason = coordination.is_killed("AGENT", envelope.agent_id)
        if killed:
            raise ActionGatewayRejection(1, "KILLSWITCH_TRIGGERED", f"Agent execution killed: {reason}")

    def _step_02_resolve_tenant(self, envelope: ActionEnvelope):
        if not envelope.tenant_id or envelope.tenant_id == "default":
            raise ActionGatewayRejection(2, "INVALID_TENANT", "Unauthenticated or default tenant rejected.")

    def _step_03_resolve_company(self, envelope: ActionEnvelope):
        if not envelope.company_id:
            raise ActionGatewayRejection(3, "MISSING_COMPANY", "Company context must be specified.")

    def _step_04_resolve_agent(self, envelope: ActionEnvelope):
        with engine.connection(workload=WorkloadType.CONTROL_PLANE) as conn:
            cursor = conn.execute(
                "SELECT lifecycle_state, is_quarantined FROM governed_agents WHERE agent_id = ? AND tenant_id = ?",
                (envelope.agent_id, envelope.tenant_id),
            )
            row = cursor.fetchone()
            if row:
                state, quarantined = row[0], row[1]
                if quarantined or state in ("QUARANTINED", "REVOKED", "SUSPENDED"):
                    raise ActionGatewayRejection(
                        4, "AGENT_INACTIVE", f"Agent state is {state} (quarantined={quarantined}); execution forbidden."
                    )

    def _step_05_resolve_mission(self, envelope: ActionEnvelope):
        if envelope.mission_id:
            with engine.connection(workload=WorkloadType.READ) as conn:
                cursor = conn.execute(
                    "SELECT status FROM missions WHERE mission_id = ? AND tenant_id = ?",
                    (envelope.mission_id, envelope.tenant_id),
                )
                row = cursor.fetchone()
                if row and row[0] in ("COMPLETED", "FAILED", "CANCELLED"):
                    raise ActionGatewayRejection(5, "MISSION_CLOSED", f"Target mission is {row[0]}.")

    def _step_06_resolve_capability(self, envelope: ActionEnvelope):
        if not envelope.capability_id:
            raise ActionGatewayRejection(6, "EMPTY_CAPABILITY", "Capability ID cannot be empty.")

    def _step_07_validate_target(self, envelope: ActionEnvelope):
        target = (envelope.target or "").lower()
        blocked_targets = ["localhost", "127.0.0.1", "169.254.169.254", "0.0.0.0", "file://"]
        for b in blocked_targets:
            if b in target:
                raise ActionGatewayRejection(7, "SSRF_BLOCKED", f"Target '{envelope.target}' violates network isolation policy.")

    def _step_08_classify_risk(self, envelope: ActionEnvelope) -> str:
        cap = (envelope.capability_id or "").lower()
        if any(w in cap for w in ["payment", "transfer", "refund", "charge", "invoice", "spend"]):
            return RiskClass.FINANCIAL
        if any(w in cap for w in ["delete", "drop", "purge", "revoke"]):
            return RiskClass.DESTRUCTIVE
        return envelope.risk_class or RiskClass.LOW_RISK

    def _step_09_calculate_action_hash(self, envelope: ActionEnvelope):
        if not envelope.parameters_hash:
            raise ActionGatewayRejection(9, "MISSING_HASH", "Parameters hash required.")

    def _step_13_obtain_credential(self, envelope: ActionEnvelope) -> Optional[str]:
        if envelope.credential_handle:
            return f"Bearer token_for_{envelope.credential_handle}"
        return None

    def _step_14_enforce_idempotency(self, envelope: ActionEnvelope) -> Tuple[bool, Optional[Dict[str, Any]]]:
        if envelope.idempotency_key:
            registered = coordination.set_idempotency_key(
                f"{envelope.tenant_id}:{envelope.idempotency_key}",
                envelope.parameters_hash,
                ttl_seconds=86400.0,
            )
            if not registered:
                return (True, {
                    "status": OutcomeStatus.VERIFIED,
                    "action_id": envelope.action_id,
                    "idempotency_key": envelope.idempotency_key,
                    "duplicate_suppressed": True,
                    "message": "Duplicate action suppressed by idempotency guard.",
                })
        return (False, None)

    def _step_15_execute(self, envelope: ActionEnvelope, credential: Optional[str]) -> Tuple[Dict[str, Any], Optional[str]]:
        prefix = envelope.capability_id.split(".")[0] + "."
        executor = self._subsystem_executors.get(prefix)
        if executor:
            try:
                result = executor(envelope, credential)
                return (result, None)
            except Exception as e:
                return ({}, str(e))

        return ({"execution_status": "SUCCESS", "capability": envelope.capability_id, "target": envelope.target}, None)

    def _step_16_observe(self, envelope: ActionEnvelope, raw_result: Dict[str, Any], error: Optional[str]) -> Dict[str, Any]:
        return {
            "target": envelope.target,
            "raw_status": raw_result.get("execution_status"),
            "error": error,
            "observed_at": time.time(),
        }

    def _step_17_verify(self, envelope: ActionEnvelope, observation: Dict[str, Any], raw_result: Dict[str, Any]) -> Tuple[str, float]:
        if observation.get("error"):
            return (OutcomeStatus.FAILED, 1.0)
        if observation.get("raw_status") == "SUCCESS":
            return (OutcomeStatus.VERIFIED, 0.95)
        return (OutcomeStatus.UNKNOWN_OUTCOME, 0.5)

    def _step_18_reconcile_if_needed(self, envelope: ActionEnvelope, verification_status: str, raw_result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if verification_status == OutcomeStatus.UNKNOWN_OUTCOME:
            try:
                from core.unknown_outcome_engine import unknown_outcome_engine
                rec = unknown_outcome_engine.register_unknown_outcome(
                    action_id=envelope.action_id,
                    tenant_id=envelope.tenant_id,
                    company_id=envelope.company_id,
                    employee_id=envelope.agent_id,
                    target_system=envelope.target,
                    mutation_type=envelope.capability_id,
                    parameters=envelope.parameters or {},
                    idempotency_key=envelope.idempotency_key,
                )
                return {
                    "reconciliation_status": "RECONCILIATION_REQUIRED",
                    "record_id": rec.record_id,
                    "reason": "External mutation returned ambiguous state. Blind retry blocked.",
                }
            except Exception:
                pass
        return None

    def _step_19_seal_evidence(self, envelope: ActionEnvelope, verification_status: str, raw_result: Dict[str, Any], observation: Dict[str, Any]) -> Dict[str, Any]:
        return evidence_service.record_event(
            tenant_id=envelope.tenant_id,
            company_id=envelope.company_id,
            event_type=f"ACTION_EXECUTION:{envelope.capability_id}",
            payload={
                "action_id": envelope.action_id,
                "intent": envelope.intent,
                "parameters_hash": envelope.parameters_hash,
                "risk_class": envelope.risk_class,
                "action_class": envelope.action_class,
                "verification_status": verification_status,
                "observation": observation,
            },
            agent_id=envelope.agent_id,
            action_id=envelope.action_id,
            mission_id=envelope.mission_id,
            workflow_id=envelope.workflow_id,
            causality_id=envelope.causality_id,
            verification_state=verification_status,
        )

    def _step_20_return_outcome(
        self,
        envelope: ActionEnvelope,
        verification_status: str,
        confidence: float,
        raw_result: Dict[str, Any],
        observation: Dict[str, Any],
        reconciliation_info: Optional[Dict[str, Any]],
        evidence_receipt: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "action_id": envelope.action_id,
            "status": verification_status,
            "confidence": confidence,
            "result": raw_result,
            "observation": observation,
            "reconciliation": reconciliation_info,
            "evidence": {
                "event_id": evidence_receipt.get("event_id"),
                "event_index": evidence_receipt.get("event_index"),
                "current_hash": evidence_receipt.get("current_hash"),
                "previous_hash": evidence_receipt.get("previous_hash"),
            },
            "timestamp": time.time(),
        }

    # Alias for convenience and backwards-compatibility
    evaluate = evaluate_decision_gate


# Global Action Gateway singleton instance
action_gateway = ZonataActionGateway()
