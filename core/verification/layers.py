"""
ZONATA Verification Pyramid Layers
OpenCode Step 2H: Five progressive verification layers (SCHEMA, DETERMINISTIC_CODE, CROSS_RECORD, PEER_MODEL, HUMAN).
"""

from __future__ import annotations

import ast
import operator
import re
import time
import json
import uuid
from typing import Dict, Any, List, Optional, Tuple
from decimal import Decimal

_SAFE_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_SAFE_UNARYOPS = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_CMPOPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}


def _safe_eval_assertion(expr: str, scope: Dict[str, Any]) -> Any:
    """Safely evaluate simple boolean/comparison/arithmetic assertions via AST (no eval/DoS/dunders)."""
    if len(expr) > 512:
        raise ValueError("Assertion expression exceeds 512 chars")
    tree = ast.parse(expr, mode="eval")
    node_count = 0

    def _is_num(val: Any) -> bool:
        return isinstance(val, (int, float, Decimal)) and not isinstance(val, bool)

    def _eval(node: ast.AST) -> Any:
        nonlocal node_count
        node_count += 1
        if node_count > 64:
            raise ValueError("Assertion expression exceeds max AST node budget")
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in scope:
                return scope[node.id]
            raise ValueError(f"Disallowed name in assertion: {node.id}")
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            vals = [_eval(elt) for elt in node.elts]
            return tuple(vals) if isinstance(node, ast.Tuple) else (set(vals) if isinstance(node, ast.Set) else vals)
        if isinstance(node, ast.Subscript):
            container = _eval(node.value)
            key = _eval(node.slice)
            return container[key]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
            return _SAFE_UNARYOPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, (ast.Mult, ast.Mod)) and not (_is_num(left) and _is_num(right)):
                raise ValueError("Mult/Mod only permitted on numeric operands in assertions")
            res = _SAFE_BINOPS[type(node.op)](left, right)
            if isinstance(res, str) and len(res) > 4096:
                raise ValueError("Assertion string result exceeds 4096 chars")
            return res
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(_eval(v) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(_eval(v) for v in node.values)
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                fn = _SAFE_CMPOPS.get(type(op))
                if fn is None:
                    raise ValueError(f"Disallowed comparison op: {type(op).__name__}")
                right = _eval(comparator)
                if not fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and not node.keywords:
            return len(_eval(node.args[0]))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in scope and node.func.attr == "get" and not node.keywords and 1 <= len(node.args) <= 2:
            target_obj = scope[node.func.value.id]
            if isinstance(target_obj, dict):
                return dict.get(target_obj, *[_eval(a) for a in node.args])
        raise ValueError(f"Disallowed AST node in assertion: {type(node).__name__}")

    return _eval(tree)

from core.db import db
from core.evidence_service import evidence_service
from core.work.inbox import human_inbox_service, InboxItemType
from core.verification.types import (
    VerificationLayer,
    LayerResultStatus,
    VerificationLayerResult,
    UnauthorizedLayerInvokerError,
    VerificationLayerFailedError,
)


class BaseVerificationLayer:
    """Base interface for all verification pyramid layers."""
    layer: VerificationLayer

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        raise NotImplementedError


class SchemaVerificationLayer(BaseVerificationLayer):
    """
    Layer 1: Code-verified schema checking.
    Validates deliverable payload against schema, required keys, types, and constraints.
    """
    layer = VerificationLayer.SCHEMA

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        now = time.time()
        config = config or {}
        expected_schema = config.get("schema") or task.get("output_schema") or {}
        
        deliverable = submission_data.get("deliverable", submission_data)
        if not isinstance(deliverable, dict):
            return VerificationLayerResult(
                layer=cls.layer,
                status=LayerResultStatus.FAILED,
                rule_name="DELIVERABLE_TYPE_CHECK",
                observed_value=type(deliverable).__name__,
                expected_value="dict",
                error_message="Deliverable payload must be a JSON object / dictionary.",
                evaluated_at=now,
            )

        required_fields = expected_schema.get("required", [])
        for field in required_fields:
            if field not in deliverable or deliverable[field] is None:
                return VerificationLayerResult(
                    layer=cls.layer,
                    status=LayerResultStatus.FAILED,
                    rule_name="REQUIRED_FIELD_CHECK",
                    observed_value=f"Missing: '{field}'",
                    expected_value=f"Field '{field}' present",
                    error_message=f"Schema violation: required field '{field}' is missing or null.",
                    evaluated_at=now,
                )

        type_checks = expected_schema.get("properties", {})
        for prop, prop_spec in type_checks.items():
            if prop in deliverable and deliverable[prop] is not None:
                expected_type = prop_spec.get("type")
                val = deliverable[prop]
                type_ok = True
                if expected_type == "string" and not isinstance(val, str):
                    type_ok = False
                elif expected_type == "integer" and not isinstance(val, int):
                    type_ok = False
                elif expected_type in ("number", "float") and not isinstance(val, (int, float)):
                    type_ok = False
                elif expected_type == "boolean" and not isinstance(val, bool):
                    type_ok = False
                elif expected_type == "array" and not isinstance(val, list):
                    type_ok = False
                elif expected_type == "object" and not isinstance(val, dict):
                    type_ok = False

                if not type_ok:
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.FAILED,
                        rule_name="PROPERTY_TYPE_CHECK",
                        observed_value=f"{prop}: {type(val).__name__}",
                        expected_value=f"{prop}: {expected_type}",
                        error_message=f"Type mismatch on field '{prop}': expected {expected_type}, got {type(val).__name__}",
                        evaluated_at=now,
                    )

        return VerificationLayerResult(
            layer=cls.layer,
            status=LayerResultStatus.PASSED,
            rule_name="SCHEMA_VALIDATION",
            observed_value="VALID",
            expected_value="VALID",
            evaluated_at=now,
        )


class DeterministicCodeVerificationLayer(BaseVerificationLayer):
    """
    Layer 2: Unit checks, arithmetic, date consistency, budget balance, regex checks.
    Evaluated deterministically in pure code, never by model.
    """
    layer = VerificationLayer.DETERMINISTIC_CODE

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        now = time.time()
        config = config or {}
        deliverable = submission_data.get("deliverable", submission_data)

        # 1. Arithmetic Assertions
        arithmetic_rules = config.get("arithmetic_checks", [])
        for rule in arithmetic_rules:
            calc_type = rule.get("type", "sum")
            if calc_type == "sum":
                addends = [deliverable.get(f, 0) for f in rule.get("addends", [])]
                expected_total = deliverable.get(rule.get("target_total"))
                actual_sum = sum(addends)
                if expected_total is not None and actual_sum != expected_total:
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.FAILED,
                        rule_name=rule.get("rule_name", "ARITHMETIC_SUM_CHECK"),
                        observed_value=str(actual_sum),
                        expected_value=str(expected_total),
                        error_message=f"Arithmetic failure: sum of {rule.get('addends')} is {actual_sum}, does not match expected {expected_total}.",
                        evaluated_at=now,
                    )

        # 2. Date / Timestamp Consistency
        date_rules = config.get("date_checks", [])
        for drule in date_rules:
            start_field = drule.get("start_field", "start_date")
            end_field = drule.get("end_field", "end_date")
            start_val = deliverable.get(start_field)
            end_val = deliverable.get(end_field)
            if start_val and end_val:
                try:
                    # Numeric or ISO compare
                    if float(start_val) > float(end_val):
                        return VerificationLayerResult(
                            layer=cls.layer,
                            status=LayerResultStatus.FAILED,
                            rule_name="DATE_CHRONOLOGY_CHECK",
                            observed_value=f"{start_field}={start_val} > {end_field}={end_val}",
                            expected_value=f"{start_field} <= {end_field}",
                            error_message=f"Temporal inconsistency: {start_field} ({start_val}) occurs after {end_field} ({end_val}).",
                            evaluated_at=now,
                        )
                except (ValueError, TypeError):
                    if str(start_val) > str(end_val):
                        return VerificationLayerResult(
                            layer=cls.layer,
                            status=LayerResultStatus.FAILED,
                            rule_name="DATE_CHRONOLOGY_CHECK",
                            observed_value=f"{start_val} > {end_val}",
                            expected_value=f"{start_val} <= {end_val}",
                            error_message="Temporal string comparison failed.",
                            evaluated_at=now,
                        )

        # 3. Regex / Pattern Checks
        regex_rules = config.get("regex_checks", [])
        for rrule in regex_rules:
            target_field = rrule.get("field")
            pattern = rrule.get("pattern")
            if target_field and pattern and target_field in deliverable:
                val = str(deliverable[target_field])
                if not re.match(pattern, val):
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.FAILED,
                        rule_name=rrule.get("rule_name", "REGEX_PATTERN_CHECK"),
                        observed_value=val,
                        expected_value=f"Pattern: {pattern}",
                        error_message=f"Field '{target_field}' does not match required regex pattern '{pattern}'.",
                        evaluated_at=now,
                    )

        # 4. Custom Unit Expression Checks (safe AST evaluator — ZERO eval() RCE)
        custom_checks = config.get("custom_checks", [])
        for ccheck in custom_checks:
            expr = ccheck.get("expression")
            rule_name = ccheck.get("rule_name", "DETERMINISTIC_ASSERTION")
            if expr:
                try:
                    res = _safe_eval_assertion(str(expr), {"data": deliverable, "submission": submission_data})
                    if not bool(res):
                        return VerificationLayerResult(
                            layer=cls.layer,
                            status=LayerResultStatus.FAILED,
                            rule_name=rule_name,
                            observed_value="False",
                            expected_value="True",
                            error_message=f"Code assertion '{expr}' evaluated to False.",
                            evaluated_at=now,
                        )
                except Exception as ex:
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.FAILED,
                        rule_name=rule_name,
                        observed_value="ERROR",
                        expected_value="True",
                        error_message=f"Code assertion execution error: {str(ex)}",
                        evaluated_at=now,
                    )

        return VerificationLayerResult(
            layer=cls.layer,
            status=LayerResultStatus.PASSED,
            rule_name="DETERMINISTIC_CODE_VERIFICATION",
            observed_value="PASS",
            expected_value="PASS",
            evaluated_at=now,
        )


class CrossRecordVerificationLayer(BaseVerificationLayer):
    """
    Layer 3: Cross-record database reconciliation.
    Matches against stored evidence in database tables (e.g. invoice matches PO amount,
    customer ID exists, double-entry ledger is balanced).
    """
    layer = VerificationLayer.CROSS_RECORD

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        now = time.time()
        config = config or {}
        deliverable = submission_data.get("deliverable", submission_data)

        # 1. Existence / Foreign Key Consistency in Database
        existence_checks = config.get("existence_checks", [])
        for echeck in existence_checks:
            table_name = echeck.get("table")
            id_column = echeck.get("column", "id")
            field_name = echeck.get("field")
            val = deliverable.get(field_name)
            if val and table_name:
                with db.get_connection() as conn:
                    # Sanitize table and column name to alphanumeric
                    safe_table = re.sub(r"[^a-zA-Z0-9_]", "", table_name)
                    safe_col = re.sub(r"[^a-zA-Z0-9_]", "", id_column)
                    query = f"SELECT 1 FROM {safe_table} WHERE {safe_col} = ? AND tenant_id = ?"
                    row = conn.execute(query, (val, tenant_id)).fetchone()
                    if not row:
                        return VerificationLayerResult(
                            layer=cls.layer,
                            status=LayerResultStatus.FAILED,
                            rule_name=echeck.get("rule_name", "CROSS_RECORD_EXISTENCE"),
                            observed_value=f"Not found: {val}",
                            expected_value=f"Record exists in {safe_table}.{safe_col}",
                            error_message=f"Cross-record check failed: {field_name} '{val}' does not exist in table '{safe_table}'.",
                            evidence_pointers=[f"{safe_table}:{val}"],
                            evaluated_at=now,
                        )

        # 2. Value Matching against stored DB record
        value_matches = config.get("value_matches", [])
        for vmatch in value_matches:
            table_name = vmatch.get("table")
            lookup_col = vmatch.get("lookup_col", "id")
            lookup_val = deliverable.get(vmatch.get("lookup_field"))
            compare_col = vmatch.get("compare_col")
            expected_val = deliverable.get(vmatch.get("field"))

            if lookup_val and table_name and compare_col:
                safe_table = re.sub(r"[^a-zA-Z0-9_]", "", table_name)
                safe_lookup = re.sub(r"[^a-zA-Z0-9_]", "", lookup_col)
                safe_compare = re.sub(r"[^a-zA-Z0-9_]", "", compare_col)
                with db.get_connection() as conn:
                    row = conn.execute(
                        f"SELECT {safe_compare} FROM {safe_table} WHERE {safe_lookup} = ? AND tenant_id = ?",
                        (lookup_val, tenant_id)
                    ).fetchone()
                    if row:
                        db_val = row[0]
                        if str(db_val) != str(expected_val):
                            return VerificationLayerResult(
                                layer=cls.layer,
                                status=LayerResultStatus.FAILED,
                                rule_name=vmatch.get("rule_name", "CROSS_RECORD_VALUE_MATCH"),
                                observed_value=str(expected_val),
                                expected_value=str(db_val),
                                error_message=f"Cross-record value mismatch for {vmatch.get('field')}: got {expected_val}, stored record in {safe_table} has {db_val}.",
                                evidence_pointers=[f"{safe_table}:{lookup_val}"],
                                evaluated_at=now,
                            )

        return VerificationLayerResult(
            layer=cls.layer,
            status=LayerResultStatus.PASSED,
            rule_name="CROSS_RECORD_VERIFICATION",
            observed_value="MATCH",
            expected_value="MATCH",
            evaluated_at=now,
        )


class PeerModelVerificationLayer(BaseVerificationLayer):
    """
    Layer 4: Peer model review with critic rubric and evidence citations.
    RULE 17 & COLLUSION GUARD:
    The task's own assignee principal CAN NEVER invoke Layer 4.
    Only the verification engine / independent auditor may invoke this layer.
    """
    layer = VerificationLayer.PEER_MODEL

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        now = time.time()
        assignee_id = task.get("assignee_id")
        
        # Rule 17 & Collusion check
        if invoker_id == assignee_id:
            raise UnauthorizedLayerInvokerError(
                f"Task assignee '{assignee_id}' cannot call Layer 4 PEER_MODEL verification. "
                "Collusion prevention: Peer model verification must be invoked independently by the verification engine."
            )

        config = config or {}
        rubric = config.get("rubric", {
            "completeness_weight": 0.4,
            "accuracy_weight": 0.4,
            "evidence_weight": 0.2,
            "min_passing_score": 75.0,
        })
        min_passing = rubric.get("min_passing_score", 75.0)

        deliverable = submission_data.get("deliverable", submission_data)
        evaluator = config.get("critic_evaluator")
        critic_eval = None

        if callable(evaluator):
            try:
                critic_eval = evaluator(
                    task=task, deliverable=deliverable, rubric=rubric,
                    tenant_id=tenant_id, company_id=company_id,
                )
            except Exception as e:
                return VerificationLayerResult(
                    layer=cls.layer,
                    status=LayerResultStatus.SKIPPED,
                    rule_name="PEER_MODEL_UNAVAILABLE",
                    observed_value="UNAVAILABLE",
                    expected_value=f"Min Score: {min_passing}",
                    error_message=f"Independent critic failed: {e}",
                    evaluated_at=now,
                )
        else:
            # Invoke an independent critic model via LLM gateway rather than returning hardcoded scores.
            try:
                from core.ports.llm import llm_gateway, ModelTier
                prompt = (
                    "You are an independent auditor. Score the deliverable against the rubric. "
                    "Return ONLY JSON with keys weighted_score (0-100), accuracy, completeness, "
                    "evidence_quality, evidence_references (array), and critic_notes.\n"
                    f"Rubric: {json.dumps(rubric)}\n"
                    f"Deliverable: {json.dumps(deliverable, default=str)}"
                )
                llm_result = llm_gateway.generate(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    tier=ModelTier.WORKER,
                    prompt=prompt,
                    max_tokens=800,
                    temperature=0.0,
                )
                critic_eval = json.loads(llm_result.text)
            except Exception as e:
                return VerificationLayerResult(
                    layer=cls.layer,
                    status=LayerResultStatus.SKIPPED,
                    rule_name="PEER_MODEL_UNAVAILABLE",
                    observed_value="UNAVAILABLE",
                    expected_value=f"Min Score: {min_passing}",
                    error_message=f"Independent critic unavailable: {e}",
                    evaluated_at=now,
                )

        try:
            critic_score = float(critic_eval.get("weighted_score"))
        except (TypeError, ValueError, AttributeError):
            return VerificationLayerResult(
                layer=cls.layer,
                status=LayerResultStatus.SKIPPED,
                rule_name="PEER_MODEL_INVALID_SCORECARD",
                observed_value="INVALID",
                expected_value=f"Min Score: {min_passing}",
                error_message="Critic response did not contain a numeric weighted_score.",
                evaluated_at=now,
            )

        evidence_refs = critic_eval.get("evidence_references") or []
        if not isinstance(evidence_refs, list) or not evidence_refs:
            return VerificationLayerResult(
                layer=cls.layer,
                status=LayerResultStatus.SKIPPED,
                rule_name="PEER_MODEL_NO_EVIDENCE",
                observed_value="NO_EVIDENCE",
                expected_value=f"Min Score: {min_passing}",
                error_message="Critic response did not cite any evidence references.",
                evaluated_at=now,
            )

        passed = critic_score >= min_passing
        return VerificationLayerResult(
            layer=cls.layer,
            status=LayerResultStatus.PASSED if passed else LayerResultStatus.FAILED,
            rule_name="PEER_MODEL_RUBRIC_EVALUATION",
            observed_value=f"Score: {critic_score}",
            expected_value=f"Min Score: {min_passing}",
            scorecard=critic_eval,
            evidence_pointers=evidence_refs,
            error_message=None if passed else f"Peer model rejected deliverable: score {critic_score} is below required {min_passing}.",
            evaluated_at=now,
        )


class HumanVerificationLayer(BaseVerificationLayer):
    """
    Layer 5: Human review via the durable human inbox.
    Can ONLY be resolved by a human principal (Owner or Human Employee).
    """
    layer = VerificationLayer.HUMAN

    @classmethod
    def evaluate(
        cls,
        tenant_id: str,
        company_id: str,
        task: Dict[str, Any],
        invoker_id: str,
        submission_data: Dict[str, Any],
        config: Optional[Dict[str, Any]] = None,
    ) -> VerificationLayerResult:
        now = time.time()
        task_id = task["id"]
        config = config or {}

        # Caller-supplied human_decision is never authoritative; resolution must
        # come from a persisted, human-resolved durable inbox item.
        with db.get_connection() as conn:
            existing = conn.execute(
                """
                SELECT id, status, resolved_by, resolution_data, target_principal_type
                FROM human_inbox
                WHERE task_id = ? AND tenant_id = ? AND company_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (task_id, tenant_id, company_id)
            ).fetchone()

        if existing:
            status = str(existing["status"]).upper()
            resolution = existing["resolution_data"]
            if isinstance(resolution, str):
                try:
                    resolution = json.loads(resolution)
                except Exception:
                    resolution = {}
            resolution = resolution or {}
            decision_rec = str(resolution.get("decision", "")).upper()
            target_type = str(existing["target_principal_type"] or "").upper()
            resolved_by = existing["resolved_by"]

            if status == "RESOLVED":
                resolved_lower = str(resolved_by or "").strip().lower()
                non_human_prefixes = (
                    "agent_",
                    "agt_",
                    "bot_",
                    "ai_",
                    "model_",
                    "llm_",
                    "auto_",
                    "system_",
                )
                non_human_exact = {"ai", "bot", "system", "model", "llm", "verifier_sys"}
                if (
                    target_type not in ("HUMAN", "OWNER", "EXEC_COO", "EXEC_CEO")
                    or not resolved_lower
                    or resolved_lower in non_human_exact
                    or resolved_lower.startswith(non_human_prefixes)
                ):
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.FAILED,
                        rule_name="HUMAN_INBOX_INVALID_RESOLVER",
                        observed_value="NON_HUMAN_OR_UNATTRIBUTED",
                        expected_value="HUMAN",
                        error_message="Inbox item was not resolved by an attributed human principal.",
                        evaluated_at=now,
                    )
                if decision_rec == "APPROVED":
                    return VerificationLayerResult(
                        layer=cls.layer,
                        status=LayerResultStatus.PASSED,
                        rule_name="HUMAN_INBOX_REVIEW",
                        observed_value="APPROVED",
                        expected_value="APPROVED",
                        evaluated_at=now,
                    )
                return VerificationLayerResult(
                    layer=cls.layer,
                    status=LayerResultStatus.FAILED,
                    rule_name="HUMAN_INBOX_REVIEW",
                    observed_value="REJECTED",
                    expected_value="APPROVED",
                    error_message=resolution.get("reason", "Human rejected the task in inbox review."),
                    evaluated_at=now,
                )
            return VerificationLayerResult(
                layer=cls.layer,
                status=LayerResultStatus.SKIPPED,
                rule_name="HUMAN_INBOX_PENDING",
                observed_value="PENDING_HUMAN_DECISION",
                expected_value="APPROVED",
                error_message="Awaiting human review in inbox.",
                evaluated_at=now,
            )

        # Create durable inbox item
        item = human_inbox_service.create_item(
            tenant_id=tenant_id,
            company_id=company_id,
            item_type=InboxItemType.TASK_APPROVAL,
            title=f"Verification Review for Task: {task.get('title', task_id)}",
            context_data={"task": task, "submission": submission_data},
            target_principal_type="OWNER",
            target_principal_id="principal_owner",
            decision_needed="APPROVE_OR_REJECT",
            task_id=task_id,
        )

        return VerificationLayerResult(
            layer=cls.layer,
            status=LayerResultStatus.SKIPPED,
            rule_name="HUMAN_INBOX_CREATED",
            observed_value=f"Inbox Item: {item['id']}",
            expected_value="APPROVED",
            error_message="Enqueued to human inbox for signoff.",
            evaluated_at=now,
        )
