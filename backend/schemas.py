from enum import Enum
"""
Pydantic schemas for request validation and response serialization.

Strict validation ensures:
- Only allowed device types ('windows', 'android') can be registered.
- Only allowed proposal actions can be submitted.
- Approval states cannot be dictated by caller or AI inputs.
- Extra/unexpected fields are strictly forbidden (extra='forbid').
- Malformed and whitespace-only payloads are rejected.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Allowed device types for local prototyping
ALLOWED_DEVICE_TYPES = {"windows", "android"}

# Allowed proposal actions per Phase 2 specifications
ALLOWED_ACTION_TYPES = {
    "get_system_status",
    "launch_app",
    "list_selected_folder",
    "create_file"
}


class DeviceCreate(BaseModel):
    """Registration request for a device."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=100, description="Human-readable device name")
    device_name: Optional[str] = Field(default=None, min_length=1, max_length=100, description="Alternative alias for device name")
    device_type: str = Field(min_length=1, max_length=20, description="Target device architecture ('windows' or 'android')")

    model_config = ConfigDict(extra="forbid")

    @field_validator("name", "device_name")
    @classmethod
    def validate_non_empty_names(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Device name cannot be blank or whitespace only")
        return v.strip() if v else None

    @field_validator("device_type")
    @classmethod
    def validate_device_type(cls, v: str) -> str:
        clean = (v or "").strip().lower()
        if clean not in ALLOWED_DEVICE_TYPES:
            raise ValueError(
                f"Unknown device type '{v}'. Allowed types are: {sorted(list(ALLOWED_DEVICE_TYPES))}"
            )
        return clean

    @model_validator(mode="after")
    def validate_at_least_one_name(self) -> "DeviceCreate":
        if not self.name and not self.device_name:
            raise ValueError("Either 'name' or 'device_name' must be provided")
        return self

    @property
    def resolved_name(self) -> str:
        return (self.name or self.device_name or "Unnamed Device").strip()


class DeviceResponse(BaseModel):
    """
    Device registration summary.
    
    Security:
    - Never exposes credential_hash or cryptographic private secrets to callers.
    """
    device_id: str = Field(validation_alias="id")
    name: str
    device_type: str
    platform: Optional[str] = "windows"
    identity_status: Optional[str] = "REGISTERED"
    last_authenticated_at: Optional[datetime] = None
    credential_version: Optional[int] = 1
    registered_at: datetime
    is_active: bool

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class SignedApprovalDecision(BaseModel):
    """Cryptographically signed approval decision payload."""
    proposal_id: str = Field(min_length=1, max_length=36, description="Target proposal UUID")
    device_id: str = Field(min_length=1, max_length=36, description="Approving device UUID")
    action_binding_hash: str = Field(min_length=64, max_length=64, description="Action binding fingerprint")
    nonce: str = Field(min_length=16, max_length=128, description="Cryptographic one-time nonce")
    expires_at: datetime = Field(description="ISO 8601 signature expiration timestamp")
    signature: str = Field(min_length=32, max_length=256, description="Hex-encoded signature digest")

    model_config = ConfigDict(extra="forbid")


class ProposalCreate(BaseModel):
    """
    Submission of a new action proposal.
    
    Security:
    - Extra fields are strictly forbidden to reject model injection attempts (e.g. status, is_approved).
    - Expiry seconds must be bounded between 10 seconds and 86,400 seconds (24h).
    """
    device_id: str = Field(min_length=1, max_length=36, description="UUID of the registered target device")
    action_type: str = Field(min_length=1, max_length=50, description="Requested action")
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Action-specific parameters")
    risk_assessment: Optional[str] = Field(default="Standard human review required", min_length=1, max_length=1000, description="Risk summary")
    expiry_seconds: Optional[int] = Field(default=900, ge=10, le=86400, description="Proposal time-to-live in seconds (10 to 86400)")

    model_config = ConfigDict(extra="forbid")

    @field_validator("device_id")
    @classmethod
    def validate_device_id_format(cls, v: str) -> str:
        clean = (v or "").strip()
        if not clean:
            raise ValueError("device_id cannot be blank")
        return clean

    @field_validator("action_type")
    @classmethod
    def validate_action_type(cls, v: str) -> str:
        clean = (v or "").strip().lower()
        if clean not in ALLOWED_ACTION_TYPES:
            raise ValueError(
                f"Unknown action '{v}'. Allowed actions are: {sorted(list(ALLOWED_ACTION_TYPES))}"
            )
        return clean


class ProposalResponse(BaseModel):
    """Full detail of an action proposal, its current status, and action binding hash."""
    approval_id: str = Field(validation_alias="id")
    device_id: str
    action_type: str
    parameters: Dict[str, Any]
    risk_assessment: str
    action_binding_hash: str
    status: str
    created_at: datetime
    expires_at: datetime
    decision: Optional[str] = None
    decided_at: Optional[datetime] = None
    decided_by: Optional[str] = None
    decision_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class DecisionCreate(BaseModel):
    """Human decision payload to approve or deny a proposal."""
    decision: str = Field(min_length=1, max_length=20, description="Human decision: 'approve' or 'deny'")
    decided_by: Optional[str] = Field(default="local_human_operator", min_length=1, max_length=100, description="Identifier of the decider")
    reason: Optional[str] = Field(default=None, max_length=500, description="Optional justification or context")

    model_config = ConfigDict(extra="forbid")

    @field_validator("decision")
    @classmethod
    def validate_decision(cls, v: str) -> str:
        clean = (v or "").strip().lower()
        if clean not in {"approve", "deny"}:
            raise ValueError("Decision must be either 'approve' or 'deny'")
        return clean


class AuditLogResponse(BaseModel):
    """Immutable audit record."""
    audit_id: str = Field(validation_alias="id")
    approval_id: Optional[str] = None
    event_type: str
    actor: str
    details: Dict[str, Any]
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class HealthResponse(BaseModel):
    """Gateway health and operational status."""
    status: str
    service: str
    version: str
    timestamp: datetime


# Conversation and explicit personal-memory schemas

class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=120)
    store_messages: bool = Field(default=False, strict=True)
    model_config = ConfigDict(extra="forbid")

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title cannot be blank")
        return value.strip()


class ConversationResponse(BaseModel):
    id: str
    title: str
    store_messages: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ConversationMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    model_config = ConfigDict(extra="forbid")

    @field_validator("content")
    @classmethod
    def content_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content cannot be blank")
        return value.strip()


class ConversationMessageResponse(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ConversationTurnResponse(BaseModel):
    conversation_id: str
    stored: bool
    reply: str
    model_config = ConfigDict(extra="forbid")


class MemoryCategory(str, Enum):
    FACT = "FACT"
    PREFERENCE = "PREFERENCE"
    CONSTRAINT = "CONSTRAINT"
    PROJECT_CONTEXT = "PROJECT_CONTEXT"
    NOTE = "NOTE"


class MemoryStatus(str, Enum):
    STAGED_FOR_APPROVAL = "STAGED_FOR_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"
    ARCHIVED = "ARCHIVED"


class PersonalMemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    explicitly_approved: bool = Field(strict=True)
    category: MemoryCategory = MemoryCategory.FACT
    key_entity: Optional[str] = Field(default=None, max_length=100)
    model_config = ConfigDict(extra="forbid")

    @field_validator("content")
    @classmethod
    def memory_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content cannot be blank")
        return value.strip()

    @field_validator("explicitly_approved")
    @classmethod
    def require_approval(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("explicitly_approved must be true to save a memory")
        return value


class PersonalMemoryResponse(BaseModel):
    id: str
    content: str
    created_at: datetime
    category: str = "FACT"
    status: str = "APPROVED"
    source_type: str = "DIRECT_USER"
    source_id: Optional[str] = None
    key_entity: Optional[str] = None
    superseded_by_id: Optional[str] = None
    updated_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class PersonalMemorySuggestionCreate(BaseModel):
    """User-submitted candidate memory; it is staged and never context eligible."""
    content: str = Field(min_length=1, max_length=2000)
    category: MemoryCategory = MemoryCategory.FACT
    key_entity: Optional[str] = Field(default=None, max_length=100)
    model_config = ConfigDict(extra="forbid")

    @field_validator("content")
    @classmethod
    def suggestion_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content cannot be blank")
        return value.strip()


class PersonalMemoryCorrection(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    explicitly_approved: bool = Field(strict=True)
    category: Optional[MemoryCategory] = None
    key_entity: Optional[str] = Field(default=None, max_length=100)
    model_config = ConfigDict(extra="forbid")

    @field_validator("content")
    @classmethod
    def correction_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content cannot be blank")
        return value.strip()

    @field_validator("explicitly_approved")
    @classmethod
    def correction_requires_approval(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("explicitly_approved must be true to correct a memory")
        return value


class MemoryConflictResolutionType(str, Enum):
    REPLACE = "REPLACE"
    COEXIST = "COEXIST"
    CANCEL = "CANCEL"


class MemoryConflictResolution(BaseModel):
    resolution: MemoryConflictResolutionType
    conflicting_memory_id: Optional[str] = Field(default=None, min_length=1, max_length=36)
    scope: Optional[str] = Field(default=None, min_length=1, max_length=40)
    model_config = ConfigDict(extra="forbid")


class MemoryConflictPair(BaseModel):
    first: PersonalMemoryResponse
    second: PersonalMemoryResponse
    requires_resolution: bool = True


# Telemetry Schemas

class BatteryInfo(BaseModel):
    percent: Optional[int] = Field(default=None, ge=0, le=100, description="Battery percentage (0-100)")
    is_plugged_in: Optional[bool] = Field(default=None, description="Whether AC adapter is connected")
    status: Optional[str] = Field(default="unknown", description="Battery status: discharging, charging, full, not_present, unknown")

    model_config = ConfigDict(extra="forbid")


class CpuInfo(BaseModel):
    percent_usage: float = Field(ge=0.0, le=100.0, description="CPU utilization percentage (0-100)")
    logical_cores: int = Field(ge=1, description="Number of logical CPU cores")
    physical_cores: Optional[int] = Field(default=None, ge=1, description="Number of physical CPU cores")
    model: Optional[str] = Field(default=None, max_length=150, description="CPU processor model")

    model_config = ConfigDict(extra="forbid")


class MemoryInfo(BaseModel):
    total_gb: float = Field(gt=0.0, description="Total physical RAM in gigabytes")
    available_gb: float = Field(ge=0.0, description="Available physical RAM in gigabytes")
    used_gb: float = Field(ge=0.0, description="Used RAM in gigabytes")
    percent_used: float = Field(ge=0.0, le=100.0, description="RAM utilization percentage (0-100)")

    model_config = ConfigDict(extra="forbid")


class DiskInfo(BaseModel):
    drive: str = Field(min_length=1, max_length=10, description="Drive letter, e.g. C:")
    total_gb: float = Field(gt=0.0, description="Total drive capacity in gigabytes")
    free_gb: float = Field(ge=0.0, description="Free space in gigabytes")
    used_gb: float = Field(ge=0.0, description="Used space in gigabytes")
    percent_used: float = Field(ge=0.0, le=100.0, description="Disk utilization percentage (0-100)")

    model_config = ConfigDict(extra="forbid")


class SystemInfo(BaseModel):
    os_name: str = Field(min_length=1, max_length=50, description="Operating system name")
    os_release: str = Field(min_length=1, max_length=50, description="OS release version")
    os_version: str = Field(min_length=1, max_length=100, description="Kernel or build version")
    hostname: str = Field(min_length=1, max_length=100, description="Host machine name")
    uptime_hours: float = Field(ge=0.0, description="System uptime in hours")

    model_config = ConfigDict(extra="forbid")


class TelemetrySnapshotCreate(BaseModel):
    """Structured telemetry snapshot payload submitted by device agent."""
    device_id: str = Field(min_length=1, max_length=36, description="Registered device UUID")
    system: SystemInfo
    cpu: CpuInfo
    memory: MemoryInfo
    disk: DiskInfo
    battery: Optional[BatteryInfo] = None
    captured_at: Optional[datetime] = None

    model_config = ConfigDict(extra="forbid")


class TelemetrySnapshotResponse(BaseModel):
    """Summary of recorded telemetry snapshot."""
    id: str
    device_id: str
    snapshot: Dict[str, Any]
    cpu_percent: float
    memory_percent: float
    battery_percent: Optional[int] = None
    is_charging: Optional[bool] = None
    disk_percent: float
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class TelemetryExplanation(BaseModel):
    """AI natural-language explanation and health analysis of device telemetry."""
    device_id: str
    device_name: str
    health_rating: str  # OPTIMAL, GOOD, ATTENTION_NEEDED, CRITICAL
    summary: str
    key_findings: List[str]
    battery_analysis: Optional[str] = None
    performance_analysis: str
    storage_analysis: str
    recommendations: List[str]
    timestamp: datetime

    model_config = ConfigDict(extra="forbid")


# Resource Capability & Telemetry-Informed Planning Schemas

class CapabilityClassification(str, Enum):
    NORMAL = "NORMAL"
    LIGHTWEIGHT = "LIGHTWEIGHT"
    DEFERRED = "DEFERRED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ResourceCapabilityAssessment(BaseModel):
    """Deterministic hardware capability evaluation based on trusted Windows telemetry."""
    device_id: str
    classification: CapabilityClassification
    cpu_percent: Optional[float] = None
    logical_cores: Optional[int] = None
    total_ram_gb: Optional[float] = None
    available_ram_gb: Optional[float] = None
    ram_percent_used: Optional[float] = None
    disk_total_gb: Optional[float] = None
    disk_free_gb: Optional[float] = None
    disk_percent_used: Optional[float] = None
    battery_percent: Optional[int] = None
    is_plugged_in: Optional[bool] = None
    battery_status: Optional[str] = None
    telemetry_freshness_seconds: Optional[float] = None
    is_stale: bool = False
    reasons: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    workload_suitability: str = ""
    thermal_measurements: str = "Unavailable (user-space agent does not collect thermal sensors)"
    battery_health_wear: str = "Unavailable (battery wear metrics are not collected)"
    workload_estimate: Optional[Dict[str, Any]] = None
    evaluated_at: datetime

    model_config = ConfigDict(extra="forbid")


# Task Intelligence Schemas

class TaskIntent(str, Enum):
    QUESTION = "QUESTION"
    CONVERSATIONAL = "CONVERSATIONAL"
    REMINDER = "REMINDER"
    INQUIRY = "INQUIRY"
    ACTIONABLE = "ACTIONABLE"
    COMPLEX_PLAN = "COMPLEX_PLAN"


class TaskPlanStatus(str, Enum):
    DRAFT = "DRAFT"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class SubTaskStatus(str, Enum):
    PENDING = "PENDING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    READY = "READY"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class TaskPriority(str, Enum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RiskLevel(str, Enum):
    INFORMATIONAL = "INFORMATIONAL"
    LOW_RISK = "LOW_RISK"
    CONSEQUENTIAL = "CONSEQUENTIAL"


class TaskPlanRequest(BaseModel):
    """Request to create a task plan from natural language."""
    goal: str = Field(min_length=1, max_length=2000, description="Natural language goal or task request")
    device_id: Optional[str] = Field(default=None, max_length=36, description="Target device ID")
    model_config = ConfigDict(extra="forbid")

    @field_validator("goal")
    @classmethod
    def goal_not_blank(cls, v: str) -> str:
        clean = (v or "").strip()
        if not clean:
            raise ValueError("goal cannot be blank or whitespace only")
        return clean


class SubTaskResponse(BaseModel):
    """Structured subtask representation."""
    id: str
    order_index: int
    title: str
    description: str
    priority: str
    dependencies: List[str]
    completion_criteria: str
    status: str
    action_type: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False
    proposal_id: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TaskPlanResponse(BaseModel):
    """Complete task plan with status, intent, risk level, and subtasks."""
    id: str
    device_id: Optional[str] = None
    goal: str
    intent: str
    risk_level: str
    status: str
    summary: str
    clarification_prompt: Optional[str] = None
    subtasks: List[SubTaskResponse] = Field(default_factory=list)
    created_at: datetime
    capability_assessment: Optional[ResourceCapabilityAssessment] = None

    model_config = ConfigDict(from_attributes=True)


class LLMSubTaskDraft(BaseModel):
    """Internal schema for validating model subtask draft."""
    step_id: str = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1, max_length=1000)
    priority: Optional[str] = "NORMAL"
    dependencies: List[str] = Field(default_factory=list)
    completion_criteria: str = Field(min_length=1, max_length=500)
    action_type: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    model_config = ConfigDict(extra="forbid")


class LLMPlanDraft(BaseModel):
    """Internal schema for validating complete model plan draft."""
    intent: str
    summary: str
    needs_clarification: bool = False
    clarification_prompt: Optional[str] = None
    subtasks: List[LLMSubTaskDraft] = Field(default_factory=list)
    model_config = ConfigDict(extra="forbid")


# Phase 3.4 Context Assembly & Prompt Budget Schemas

class SectionBreakdownSchema(BaseModel):
    """Diagnostic metrics and character accounting for an assembled context section."""
    name: str
    raw_chars: int
    budget_chars: int
    actual_chars: int
    item_count: int
    truncated: bool
    model_config = ConfigDict(extra="forbid")


class ContextPreviewRequest(BaseModel):
    """Request payload for deterministic context assembly preview without model invocation."""
    query: str = Field(min_length=1, max_length=4000, description="User query or goal to assemble context for")
    conversation_id: Optional[str] = Field(default=None, max_length=36, description="Optional conversation ID for opted-in history")
    task_plan_id: Optional[str] = Field(default=None, max_length=36, description="Optional task plan ID to assemble context for")
    max_total_chars: Optional[int] = Field(default=4000, ge=500, le=20000, description="Total character budget ceiling")
    system_instruction: Optional[str] = Field(default=None, max_length=1000, description="Optional custom system instruction")
    model_config = ConfigDict(extra="forbid")

    @field_validator("query")
    @classmethod
    def validate_query_not_blank(cls, v: str) -> str:
        clean = (v or "").strip()
        if not clean:
            raise ValueError("query cannot be blank or whitespace only")
        return clean


class ContextPreviewResponse(BaseModel):
    """Detailed preview of assembled prompt context, sections, and budget accounting."""
    assembled_prompt: str
    system_instruction: str
    total_chars: int
    budget_max_chars: int
    section_breakdown: Dict[str, SectionBreakdownSchema]
    included_memory_ids: List[str]
    included_task_ids: List[str]
    included_proposal_ids: List[str]
    truncated_sections: List[str]
    model_config = ConfigDict(extra="forbid")
