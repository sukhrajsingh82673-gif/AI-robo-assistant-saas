"""
ZONATA Universal AI Co-worker Fabric — Core Contracts & Data Models
Defines machine-readable capabilities, execution states, leases, worker profiles,
and provider contracts.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Any, Set
import time
import uuid

class CapabilityCategory(str, Enum):
    DESKTOP = "DESKTOP"
    BROWSER = "BROWSER"
    API = "API"
    RPA = "RPA"
    VISUAL_CUA = "VISUAL_CUA"
    TERMINAL = "TERMINAL"
    DISCOVERY = "DISCOVERY"
    FILE = "FILE"
    SYSTEM = "SYSTEM"
    ENGINEERING = "ENGINEERING"
    REASONING = "REASONING"


class CapabilityAvailabilityStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    INSTALLED = "INSTALLED"
    RUNNABLE = "RUNNABLE"
    HEALTHY = "HEALTHY"
    QUALIFIED = "QUALIFIED"

class QualificationStatus(str, Enum):
    REAL_PRODUCTION_QUALIFIED = "REAL_PRODUCTION_QUALIFIED"
    PARTIALLY_QUALIFIED = "PARTIALLY_QUALIFIED"
    ADAPTER_ONLY = "ADAPTER_ONLY"
    BLOCKED_EXTERNAL_DEPENDENCY = "BLOCKED_EXTERNAL_DEPENDENCY"
    UNAVAILABLE = "UNAVAILABLE"

class DeterminismLevel(str, Enum):
    DETERMINISTIC = "DETERMINISTIC"
    STOCHASTIC = "STOCHASTIC"
    SEMI_DETERMINISTIC = "SEMI_DETERMINISTIC"

class ReproducibilityLevel(str, Enum):
    EXACT = "EXACT"
    HIGH = "HIGH"
    APPROXIMATE = "APPROXIMATE"
    LOW = "LOW"

class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

class CostClass(str, Enum):
    FREE = "FREE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

class LatencyClass(str, Enum):
    SUB_SECOND = "SUB_SECOND"
    FAST = "FAST"
    MEDIUM = "MEDIUM"
    SLOW = "SLOW"

class ProviderHealthStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    CRASHED = "CRASHED"

class ExecutionState(str, Enum):
    # 7 Required Mutation / Idempotency States
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    CANCELLED = "CANCELLED"

    # Governance Pipeline Lifecycle States
    DISCOVER = "DISCOVER"
    UNDERSTAND = "UNDERSTAND"
    CHECK_CAPABILITIES = "CHECK_CAPABILITIES"
    PLAN = "PLAN"
    RISK_ASSESS = "RISK_ASSESS"
    REQUEST_AUTHORITY = "REQUEST_AUTHORITY"
    REQUEST_APPROVAL = "REQUEST_APPROVAL"
    PREPARE = "PREPARE"
    EXECUTE = "EXECUTE"
    OBSERVE = "OBSERVE"
    VERIFY = "VERIFY"
    COMMIT = "COMMIT"
    EVIDENCE = "EVIDENCE"
    SUCCESS = "SUCCESS"
    
    # Failure & Branching States
    EXECUTION_FAILURE = "EXECUTION_FAILURE"
    DIAGNOSE = "DIAGNOSE"
    RECOVER = "RECOVER"
    RETRY_FALLBACK = "RETRY_FALLBACK"
    VERIFY_UNCERTAIN = "VERIFY_UNCERTAIN"
    POLICY_DENIED = "POLICY_DENIED"
    KILLSWITCH = "KILLSWITCH"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    PAUSED_TAKEOVER = "PAUSED_TAKEOVER"

class Reversibility(str, Enum):
    REVERSIBLE = "REVERSIBLE"
    PARTIALLY_REVERSIBLE = "PARTIALLY_REVERSIBLE"
    IRREVERSIBLE = "IRREVERSIBLE"

class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"

class SupervisedControlMode(str, Enum):
    AI_CONTROL = "AI_CONTROL"
    HUMAN_CONTROL = "HUMAN_CONTROL"
    HUMAN_TAKEOVER = "HUMAN_TAKEOVER"
    PAUSED = "PAUSED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    VERIFYING = "VERIFYING"
    FAILED = "FAILED"
    RECOVERING = "RECOVERING"


@dataclass
class CapabilityDefinition:
    capability_id: str
    name: str
    description: str
    category: CapabilityCategory
    providers: List[str]
    preferred_provider: str
    fallback_providers: List[str] = field(default_factory=list)
    supported_platforms: List[str] = field(default_factory=lambda: ["linux", "windows", "darwin"])
    platforms: List[str] = field(default_factory=lambda: ["linux", "windows", "darwin"])
    risk_level: RiskLevel = RiskLevel.LOW
    requires_authorization: bool = True
    requires_human_approval: bool = False
    requires_verification: bool = True
    supports_rollback: bool = False
    supports_dry_run: bool = True
    supports_idempotency: bool = True
    timeout_sec: float = 60.0
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 3, "backoff_factor": 2.0})
    cost_class: CostClass = CostClass.LOW
    latency_class: LatencyClass = LatencyClass.FAST
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_schema: Dict[str, Any] = field(default_factory=dict)
    required_permissions: List[str] = field(default_factory=list)
    required_credentials: List[str] = field(default_factory=list)
    verification_methods: List[str] = field(default_factory=lambda: ["independent_inspection"])
    rollback_methods: List[str] = field(default_factory=list)
    idempotency_strategy: str = "idempotency_key"
    estimated_cost: float = 0.0
    determinism_level: DeterminismLevel = DeterminismLevel.DETERMINISTIC
    reproducibility_level: ReproducibilityLevel = ReproducibilityLevel.HIGH
    health_status: ProviderHealthStatus = ProviderHealthStatus.AVAILABLE
    availability_status: str = "AVAILABLE"
    installation_status: str = "INSTALLED"
    runtime_status: str = "RUNNABLE"
    last_success: Optional[float] = None
    last_failure: Optional[float] = None
    qualification_status: QualificationStatus = QualificationStatus.REAL_PRODUCTION_QUALIFIED
    evidence_requirements: List[str] = field(default_factory=lambda: ["execution_log", "output_hash"])
    architectures: List[str] = field(default_factory=lambda: ["x86_64", "aarch64", "arm64"])
    required_resources: Dict[str, Any] = field(default_factory=lambda: {"cpu_cores": 1, "ram_mb": 512, "gpu_required": False})
    worker_types: List[str] = field(default_factory=lambda: ["STANDARD_WORKER"])
    runtime_versions: Dict[str, str] = field(default_factory=dict)
    license: str = "Apache-2.0"
    security_status: str = "VERIFIED_SAFE"
    success_rate: float = 1.0
    data_access: str = "TENANT_SCOPED"
    environment: str = "SANDBOX"
    recovery_policy: Dict[str, Any] = field(
        default_factory=lambda: {
            "ladder": ["bounded_retry", "repair", "next_allowed_method", "replan", "escalate"],
            "denial_is_final": True,
        }
    )
    audit_events: List[str] = field(
        default_factory=lambda: ["capability.requested", "capability.authorized", "capability.executed", "capability.verified"]
    )

    @property
    def health(self) -> str:
        return self.health_status.value if hasattr(self.health_status, 'value') else str(self.health_status)

    @property
    def cost(self) -> float:
        return self.estimated_cost

    @property
    def latency(self) -> str:
        return self.latency_class.value if hasattr(self.latency_class, 'value') else str(self.latency_class)

    def to_canonical_dict(self) -> Dict[str, Any]:
        """Exports all canonical fields specified in ZONATA Universal Capability Specification (incl. Step 6)."""
        return {
            "capability_id": self.capability_id,
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "risk_level": self.risk_level.value if hasattr(self.risk_level, 'value') else str(self.risk_level),
            "platforms": self.platforms,
            "architectures": self.architectures,
            "required_resources": self.required_resources,
            "required_credentials": self.required_credentials,
            "providers": self.providers,
            "worker_types": self.worker_types,
            "runtime_versions": self.runtime_versions,
            "health": self.health,
            "qualification_status": self.qualification_status.value if hasattr(self.qualification_status, 'value') else str(self.qualification_status),
            "license": self.license,
            "security_status": self.security_status,
            "cost": self.cost,
            "latency": self.latency,
            "success_rate": self.success_rate,
            "evidence_requirements": self.evidence_requirements,
            "required_permissions": self.required_permissions,
            "data_access": self.data_access,
            "environment": self.environment,
            "timeout_sec": self.timeout_sec,
            "retry_policy": self.retry_policy,
            "verification_methods": self.verification_methods,
            "recovery_policy": self.recovery_policy,
            "audit_events": self.audit_events,
        }

    def __post_init__(self):
        if not self.platforms and self.supported_platforms:
            self.platforms = list(self.supported_platforms)
        elif not self.supported_platforms and self.platforms:
            self.supported_platforms = list(self.platforms)

@dataclass
class ProviderEstimate:
    provider_id: str
    estimated_duration_sec: float
    estimated_cost_usd: float
    confidence_score: float
    risk_assessment: str
    requires_visual: bool = False

@dataclass
class ExecutionResult:
    provider_id: str
    capability_id: str
    execution_id: str
    status: str  # "SUCCESS", "FAILED", "UNCERTAIN", "CANCELLED", "AUTH_REQUIRED"
    output: Any = None
    confidence: float = 1.0
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    rollback_available: bool = False
    rollback_data: Optional[Dict[str, Any]] = None
    idempotency_key: Optional[str] = None
    error_message: Optional[str] = None
    duration_ms: float = 0.0

@dataclass
class VerificationResult:
    status: VerificationStatus
    verified_by: str
    independent: bool = True
    confidence: float = 1.0
    evidence_details: Dict[str, Any] = field(default_factory=dict)
    discrepancy_notes: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

@dataclass
class CoworkerProfile:
    worker_id: str
    tenant_id: str
    role: str
    department: str
    skills: List[str]
    capabilities: List[str]
    authority_scope: Dict[str, Any]
    credential_scope: List[str]
    platform_scope: List[str]
    allowed_providers: List[str]
    risk_limit: RiskLevel = RiskLevel.MEDIUM
    working_hours: str = "24x7"
    mission_limit: int = 10
    budget_limit: float = 50.0
    status: str = "ACTIVE"
    created_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionLease:
    lease_id: str
    task_id: str
    worker_id: str
    acquired_at: float
    expires_at: float
    heartbeat_at: float
    status: str = "ACTIVE"  # "ACTIVE", "EXPIRED", "RELEASED"

@dataclass
class TaskNode:
    task_id: str
    mission_id: str
    title: str
    capability_id: str
    preferred_provider: Optional[str] = None
    selected_provider: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    state: ExecutionState = ExecutionState.DISCOVER
    risk_level: RiskLevel = RiskLevel.LOW
    idempotency_key: str = field(default_factory=lambda: str(uuid.uuid4()))
    dependencies: List[str] = field(default_factory=list)
    result: Optional[ExecutionResult] = None
    verification: Optional[VerificationResult] = None
    attempts: int = 0
    max_retries: int = 3
    error_history: List[str] = field(default_factory=list)

@dataclass
class ExecutionGraph:
    mission_id: str
    tenant_id: str
    owner_objective: str
    nodes: Dict[str, TaskNode] = field(default_factory=dict)
    current_index: int = 0
    status: ExecutionState = ExecutionState.PLAN
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

@dataclass
class RoutingDecision:
    decision_id: str
    tenant_id: str
    requested_capability: str
    candidate_providers: List[str]
    selected_provider: str
    reason: Dict[str, Any]
    fallbacks: List[str]
    platform: str = "linux"
    timestamp: float = field(default_factory=time.time)

