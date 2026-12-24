"""
SQLAlchemy data models for Genesis Shadow Approval Gateway.

Security Controls:
- Device records represent development-level registration, NOT cryptographic authentication.
- Action proposals include a deterministic SHA-256 action_binding_hash that binds the approval
  to the exact device, action type, and parameter payload.
- Proposal parameters and binding hashes are immutable after creation.
- Audit table is strictly append-only, enforced at both the SQLAlchemy ORM layer and SQLite trigger level.
"""

from datetime import datetime, timezone
import json
import uuid
from sqlalchemy import Column, String, DateTime, Boolean, Text, ForeignKey, Integer, Float, event
from sqlalchemy.orm import relationship
from sqlalchemy.orm.attributes import get_history

from database import Base


def utc_now() -> datetime:
    """Returns current UTC datetime with timezone awareness."""
    return datetime.now(timezone.utc)


class Device(Base):
    """
    Device registry and identity store.
    
    Security Controls (Phase 4.1):
    - Stores platform metadata, device identity lifecycle status, and credential version.
    - credential_hash stores the device's cryptographic secret/key hash for signature verification.
    - Foreign key relationships to proposals, telemetry, and consumed nonces.
    """
    __tablename__ = "devices"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(100), nullable=False)
    device_type = Column(String(20), nullable=False)  # 'windows' or 'android'
    platform = Column(String(50), nullable=False, default="windows")
    identity_status = Column(String(30), nullable=False, default="REGISTERED")  # REGISTERED, PROVISIONED, TRUSTED, REVOKED
    last_authenticated_at = Column(DateTime(timezone=True), nullable=True)
    credential_version = Column(Integer, nullable=False, default=1)
    credential_hash = Column(String(128), nullable=True)
    registered_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    proposals = relationship("ApprovalProposal", back_populates="device")
    telemetry_snapshots = relationship("TelemetrySnapshot", back_populates="device", cascade="all, delete-orphan")
    consumed_nonces = relationship("ConsumedApprovalNonce", back_populates="device", cascade="all, delete-orphan")

    @property
    def device_id(self) -> str:
        return self.id


class ApprovalProposal(Base):
    """
    Stores structured proposals for actions requiring human-in-the-loop approval.
    Cryptographically binds parameters via action_binding_hash.
    """
    __tablename__ = "approval_proposals"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String(36), ForeignKey("devices.id"), nullable=False)
    action_type = Column(String(50), nullable=False)
    parameters_json = Column(Text, nullable=False, default="{}")
    risk_assessment = Column(Text, nullable=False)
    action_binding_hash = Column(String(64), nullable=False)  # SHA-256 fingerprint of action & params
    
    # State tracking: PENDING, APPROVED, DENIED, EXPIRED
    status = Column(String(20), default="PENDING", nullable=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    
    # Decision details
    decision = Column(String(20), nullable=True)  # 'approve' or 'deny'
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decided_by = Column(String(100), nullable=True)
    decision_reason = Column(Text, nullable=True)

    device = relationship("Device", back_populates="proposals")
    audit_logs = relationship("ApprovalAudit", back_populates="proposal")
    consumed_nonces = relationship("ConsumedApprovalNonce", back_populates="proposal", cascade="all, delete-orphan")

    @property
    def approval_id(self) -> str:
        return self.id

    @property
    def parameters(self) -> dict:
        try:
            return json.loads(self.parameters_json)
        except Exception:
            return {}

    @parameters.setter
    def parameters(self, val: dict):
        self.parameters_json = json.dumps(val or {})


class ApprovalAudit(Base):
    """
    Immutable local audit log recording every lifecycle event for proposals and decisions.
    Append-only guarantee: UPDATE and DELETE operations are strictly prohibited.
    """
    __tablename__ = "approval_audits"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    approval_id = Column(String(36), ForeignKey("approval_proposals.id"), nullable=True)
    event_type = Column(String(50), nullable=False)  # PROPOSAL_CREATED, DECISION_RECORDED, etc.
    actor = Column(String(100), nullable=False)
    details_json = Column(Text, nullable=False, default="{}")
    timestamp = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    proposal = relationship("ApprovalProposal", back_populates="audit_logs")

    @property
    def audit_id(self) -> str:
        return self.id

    @property
    def details(self) -> dict:
        try:
            return json.loads(self.details_json)
        except Exception:
            return {}

    @details.setter
    def details(self, val: dict):
        self.details_json = json.dumps(val or {})


class ConsumedApprovalNonce(Base):
    """
    Stores consumed cryptographic approval nonces to strictly prevent replay attacks.
    Enforces foreign-key integrity referencing approval_proposals and devices.
    """
    __tablename__ = "consumed_approval_nonces"

    nonce = Column(String(128), primary_key=True)
    proposal_id = Column(String(36), ForeignKey("approval_proposals.id", ondelete="CASCADE"), nullable=False)
    device_id = Column(String(36), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False)
    consumed_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    proposal = relationship("ApprovalProposal", back_populates="consumed_nonces")
    device = relationship("Device", back_populates="consumed_nonces")


class TelemetrySnapshot(Base):
    """
    Stores validated telemetry snapshots reported by registered devices.
    Captures CPU, memory, storage, battery, and OS diagnostics.
    """
    __tablename__ = "telemetry_snapshots"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String(36), ForeignKey("devices.id"), nullable=False)
    snapshot_json = Column(Text, nullable=False, default="{}")
    cpu_percent = Column(Float, nullable=False, default=0.0)
    memory_percent = Column(Float, nullable=False, default=0.0)
    battery_percent = Column(Integer, nullable=True)
    is_charging = Column(Boolean, nullable=True)
    disk_percent = Column(Float, nullable=False, default=0.0)
    timestamp = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    device = relationship("Device", back_populates="telemetry_snapshots")

    @property
    def snapshot(self) -> dict:
        try:
            return json.loads(self.snapshot_json)
        except Exception:
            return {}

    @snapshot.setter
    def snapshot(self, val: dict):
        self.snapshot_json = json.dumps(val or {})


class Conversation(Base):
    """Conversation metadata; chat text is retained only after opt-in."""
    __tablename__ = "conversations"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(120), nullable=False, default="New conversation")
    store_messages = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    messages = relationship("ConversationMessage", back_populates="conversation", cascade="all, delete-orphan")


class ConversationMessage(Base):
    """Persisted chat entry for conversations with storage enabled."""
    __tablename__ = "conversation_messages"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id = Column(String(36), ForeignKey("conversations.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    conversation = relationship("Conversation", back_populates="messages")


class PersonalMemory(Base):
    """Memory explicitly saved at the user's request, with advanced lifecycle metadata."""
    __tablename__ = "personal_memories"
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    content = Column(Text, nullable=False)
    category = Column(String(30), nullable=False, default="FACT")
    status = Column(String(20), nullable=False, default="APPROVED")
    source_type = Column(String(30), nullable=False, default="DIRECT_USER")
    source_id = Column(String(36), nullable=True)
    key_entity = Column(String(100), nullable=True)
    superseded_by_id = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=True)



class TaskPlan(Base):
    """
    Structured decomposition of a user goal into trackable subtasks.
    """
    __tablename__ = "task_plans"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = Column(String(36), ForeignKey("devices.id", ondelete="SET NULL"), nullable=True)
    goal = Column(Text, nullable=False)
    intent = Column(String(30), nullable=False)  # 'CONVERSATIONAL', 'QUESTION', 'REMINDER', 'INQUIRY', 'ACTIONABLE', 'COMPLEX_PLAN'
    risk_level = Column(String(20), nullable=False)  # 'INFORMATIONAL', 'LOW_RISK', 'CONSEQUENTIAL'
    status = Column(String(20), default="PENDING_APPROVAL", nullable=False)  # 'NEEDS_CLARIFICATION', 'PENDING_APPROVAL', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'
    summary = Column(Text, nullable=False)
    clarification_prompt = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    device = relationship("Device")
    subtasks = relationship("SubTask", back_populates="plan", cascade="all, delete-orphan", order_by="SubTask.order_index")


class SubTask(Base):
    """
    An individual subtask step within a TaskPlan.
    """
    __tablename__ = "subtasks"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    plan_id = Column(String(36), ForeignKey("task_plans.id"), nullable=False, index=True)
    order_index = Column(Integer, nullable=False, default=0)
    title = Column(String(150), nullable=False)
    description = Column(Text, nullable=False)
    priority = Column(String(20), nullable=False, default="NORMAL")  # 'LOW', 'NORMAL', 'HIGH', 'CRITICAL'
    dependencies_json = Column(Text, nullable=False, default="[]")  # List of resolved UUID strings
    completion_criteria = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="PENDING")  # 'PENDING', 'IN_PROGRESS', 'COMPLETED', 'FAILED', 'CANCELLED'
    
    # Action gateway linkage
    action_type = Column(String(50), nullable=True)
    parameters_json = Column(Text, nullable=False, default="{}")
    requires_approval = Column(Boolean, nullable=False, default=False)
    proposal_id = Column(String(36), ForeignKey("approval_proposals.id", ondelete="SET NULL"), nullable=True)

    plan = relationship("TaskPlan", back_populates="subtasks")
    proposal = relationship("ApprovalProposal")

    @property
    def dependencies(self) -> list:
        try:
            return json.loads(self.dependencies_json)
        except Exception:
            return []

    @dependencies.setter
    def dependencies(self, val: list):
        self.dependencies_json = json.dumps(val or [])

    @property
    def parameters(self) -> dict:
        try:
            return json.loads(self.parameters_json)
        except Exception:
            return {}

    @parameters.setter
    def parameters(self, val: dict):
        self.parameters_json = json.dumps(val or {})


# ORM-level event listeners for security enforcement

@event.listens_for(ApprovalAudit, "before_update")
def _prevent_audit_update(mapper, connection, target):
    """Rejects any attempt to update an audit log entry."""
    raise RuntimeError("approval_audits table is strictly append-only: UPDATE operations are forbidden.")


@event.listens_for(ApprovalAudit, "before_delete")
def _prevent_audit_delete(mapper, connection, target):
    """Rejects any attempt to delete an audit log entry."""
    raise RuntimeError("approval_audits table is strictly append-only: DELETE operations are forbidden.")


@event.listens_for(ApprovalProposal, "before_update")
def _prevent_proposal_tampering(mapper, connection, target):
    """
    Ensures that once an action proposal is created, its core action definition
    (device_id, action_type, parameters_json, and action_binding_hash) cannot be modified.
    """
    for field in ("device_id", "action_type", "parameters_json", "action_binding_hash"):
        hist = get_history(target, field)
        if hist.has_changes():
            raise RuntimeError(
                f"Security integrity violation: '{field}' on ApprovalProposal is immutable after creation."
            )
