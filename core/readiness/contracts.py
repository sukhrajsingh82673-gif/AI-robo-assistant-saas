"""
Step 10B.3 Cross-Step Contract Orchestration Helpers.
Connects existing sovereign subsystems across Step boundaries without duplicating logic:
- GatewayGatedWorkflowExecutor: ActionGateway policy/kill-switch gating around ProcessExecutionEngine.
- BillingToBudgetSynchronizer: BillingPort/CostCapManager/UsageLedger sync into SpendBudgetGuard.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.action_envelope import ActionEnvelope
from core.action_gateway import action_gateway
from core.authority.budget_guard import spend_budget_guard
from core.authority.profiles import authority_profile_manager
from core.authority.types import ActionClass, PrincipalType
from core.billing.cost_caps import CostCapManager
from core.billing.metering import UsageLedger
from core.billing.port import BillingPort
from core.process_packs.engine import ProcessExecutionEngine, ProcessInstance, StepExecutionRecord
from core.process_packs.schema import ProcessPack


class GatewayGatedWorkflowExecutor:
    """Enforces ActionGateway decision gate prior to each ProcessExecutionEngine step."""

    def __init__(self, process_engine: ProcessExecutionEngine):
        self.process_engine = process_engine

    def run_step_via_gateway(
        self,
        pack: ProcessPack,
        tenant_id: str,
        company_id: str,
        principal_id: str,
        principal_type: str = PrincipalType.HUMAN.value,
        principal_grade: str = "G2",
        spend_minor_units: int = 0,
        idempotency_key: Optional[str] = None,
    ) -> ProcessInstance:
        instance = self.process_engine.create_instance(
            tenant_id=tenant_id,
            company_id=company_id,
            pack=pack,
            initial_inputs={"contract": "gateway_to_workflows"},
        )
        while instance.status == "RUNNING" and instance.current_step_index < len(pack.steps):
            step = pack.steps[instance.current_step_index]
            envelope = ActionEnvelope.create(
                tenant_id=tenant_id,
                company_id=company_id,
                agent_id=principal_id,
                principal_id=principal_id,
                principal_type=principal_type,
                principal_grade=principal_grade,
                capability_id="workflow_engine",
                target=f"process:{pack.pack_id}:{step.id}",
                intent=f"Execute workflow step {step.name}",
                parameters={"budget_category": "OPERATING", "amount_minor_units": spend_minor_units},
                action_class=ActionClass.COMMIT_SPEND.value
                if spend_minor_units > 0
                else ActionClass.WRITE_INTERNAL.value,
                spend_amount_minor_units=spend_minor_units,
                idempotency_key=idempotency_key,
            )
            decision = action_gateway.evaluate_decision_gate(envelope)
            if not decision.allowed:
                instance.status = "HALTED_ANDON"
                instance.andon_incident = {
                    "rule_id": decision.rule_id,
                    "reason": decision.reason,
                    "source": "ActionGateway",
                }
                instance.records.append(
                    StepExecutionRecord(
                        step_id=step.id,
                        step_name=step.name,
                        actor=step.actor,
                        status="HALTED_ANDON",
                        duration_seconds=0.0,
                        cost_usd=0.0,
                        error=f"{decision.rule_id}: {decision.reason}",
                    )
                )
                self.process_engine.save_instance(instance)
                return instance

            budget_reserved = False
            if spend_minor_units > 0:
                budget_reserved = spend_budget_guard.reserve(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    category="OPERATING",
                    amount_minor_units=spend_minor_units,
                )
                if not budget_reserved:
                    instance.status = "HALTED_ANDON"
                    instance.andon_incident = {
                        "rule_id": "BUDGET_RESERVE_FAILED",
                        "reason": "Unable to reserve operating budget for workflow step.",
                        "source": "SpendBudgetGuard",
                    }
                    self.process_engine.save_instance(instance)
                    return instance

            try:
                instance = self.process_engine.execute_next_step(
                    instance,
                    pack,
                    step_handler=lambda s, ctx: {
                        "status": "COMPLETED",
                        "step_id": s.id,
                        "gateway_decision_id": decision.decision_id,
                    },
                )
            except Exception:
                if budget_reserved:
                    spend_budget_guard.release(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        category="OPERATING",
                        amount_minor_units=spend_minor_units,
                    )
                raise

            if budget_reserved:
                last_status = instance.records[-1].status if instance.records else ""
                if last_status == "SUCCEEDED":
                    spend_budget_guard.settle(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        category="OPERATING",
                        amount_minor_units=spend_minor_units,
                    )
                    authority_profile_manager.record_spend(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        principal_id=principal_id,
                        amount_minor_units=spend_minor_units,
                    )
                else:
                    spend_budget_guard.release(
                        tenant_id=tenant_id,
                        company_id=company_id,
                        category="OPERATING",
                        amount_minor_units=spend_minor_units,
                    )
        return instance


class BillingToBudgetSynchronizer:
    """Synchronizes billing plans, cost caps, metered usage chains, and SpendBudgetGuard."""

    def __init__(self, billing: BillingPort, ledger: UsageLedger, cost_caps: CostCapManager):
        self.billing = billing
        self.ledger = ledger
        self.cost_caps = cost_caps
        self._subscriptions: Dict[str, str] = {}

    def provision_tenant_budget(
        self,
        tenant_id: str,
        company_id: str,
        email: str,
        company_name: str,
        plan_id: str,
        hard_cap_cents: int,
    ) -> Dict[str, Any]:
        cust = self.billing.create_customer(tenant_id=tenant_id, email=email, company_name=company_name)
        sub = self.billing.create_subscription(tenant_id=tenant_id, plan_id=plan_id)
        self._subscriptions[tenant_id] = sub["subscription_id"]
        self.cost_caps.set_caps(tenant_id=tenant_id, hard_cap_cents=hard_cap_cents)
        budget = spend_budget_guard.set_budget(tenant_id, company_id, "OPERATING", hard_cap_cents)
        return {"customer": cust, "subscription": sub, "budget": budget}

    def record_metered_spend(
        self,
        tenant_id: str,
        company_id: str,
        metric: str,
        quantity: int,
        unit: str,
        amount_cents: int,
        idempotency_key: str,
    ) -> Dict[str, Any]:
        sub_id = self._subscriptions[tenant_id]
        reserved = spend_budget_guard.reserve_and_spend(
            tenant_id, company_id, "OPERATING", amount_cents
        )
        if not reserved:
            raise ValueError(f"Insufficient synced OPERATING budget for {tenant_id}:{company_id}")

        usage_rec = self.ledger.record_usage(
            tenant_id=tenant_id,
            subscription_id=sub_id,
            metric=metric,
            quantity=quantity,
            unit=unit,
            idempotency_key=idempotency_key,
        )
        provider_receipt = self.billing.report_usage(
            subscription_id=sub_id,
            metric=metric,
            quantity=quantity,
            idempotency_key=idempotency_key,
        )
        alert = self.cost_caps.record_spend(tenant_id=tenant_id, amount_cents=amount_cents)
        chain_ok, chain_err = self.ledger.verify_chain_integrity(tenant_id)
        return {
            "usage_entry_id": usage_rec.entry_id,
            "provider_receipt": provider_receipt,
            "soft_alert": alert if alert and alert.level == "SOFT_CAP" else None,
            "hard_alert": alert if alert and alert.level == "HARD_CAP" else None,
            "chain_valid": chain_ok,
            "chain_error": chain_err,
        }
