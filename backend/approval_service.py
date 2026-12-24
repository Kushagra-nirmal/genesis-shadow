"""
Approval Service and Gateway State Machine.

Handles:
- Device registration and verification
- Proposal creation, cryptographic action binding, and validation
- Immutable audit logging
- Decision handling (approve/deny) with concurrency safeguards
- Expiry detection
- Disabled execution guard (HTTP 501)
"""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import List, Optional
import uuid
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from models import Device, ApprovalProposal, ApprovalAudit, utc_now
from schemas import (
    DeviceCreate,
    ProposalCreate,
    DecisionCreate,
    ALLOWED_ACTION_TYPES,
    ALLOWED_DEVICE_TYPES
)


def compute_action_binding_hash(device_id: str, action_type: str, parameters: dict) -> str:
    """
    Computes a deterministic SHA-256 fingerprint binding the target device,
    action type, and exact arguments together.
    """
    canonical_params = json.dumps(parameters or {}, sort_keys=True, separators=(',', ':'))
    payload = f"{device_id.strip()}:{action_type.strip().lower()}:{canonical_params}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def stage_audit_event(
    db: Session,
    event_type: str,
    actor: str,
    approval_id: Optional[str] = None,
    details: Optional[dict] = None
) -> ApprovalAudit:
    """Stages an immutable audit record in the active transaction without committing."""
    audit_entry = ApprovalAudit(
        id=str(uuid.uuid4()),
        approval_id=approval_id,
        event_type=event_type,
        actor=actor,
        details_json=json.dumps(details or {}),
        timestamp=utc_now()
    )
    db.add(audit_entry)
    return audit_entry


def log_audit_event(
    db: Session,
    event_type: str,
    actor: str,
    approval_id: Optional[str] = None,
    details: Optional[dict] = None,
    commit: bool = True
) -> ApprovalAudit:
    """
    Appends an immutable audit event to the approval_audits table.
    
    If commit=True, immediately commits and refreshes the entry.
    If commit=False, stages the entry in the active transaction so that the business
    entity change and its audit record commit atomically together.
    """
    audit_entry = stage_audit_event(db, event_type, actor, approval_id, details)
    if commit:
        db.commit()
        db.refresh(audit_entry)
    return audit_entry


def register_new_device(db: Session, device_in: DeviceCreate) -> Device:
    """Registers a new device for development tracking."""
    dev_type = device_in.device_type.lower()
    if dev_type not in ALLOWED_DEVICE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid device type '{device_in.device_type}'. Allowed types: {sorted(list(ALLOWED_DEVICE_TYPES))}"
        )

    device = Device(
        id=str(uuid.uuid4()),
        name=device_in.resolved_name,
        device_type=dev_type,
        platform=dev_type,
        identity_status="REGISTERED",
        credential_version=1,
        registered_at=utc_now(),
        is_active=True
    )
    db.add(device)
    db.commit()
    db.refresh(device)

    log_audit_event(
        db=db,
        event_type="DEVICE_REGISTERED",
        actor="system",
        details={"device_id": device.id, "name": device.name, "device_type": device.device_type}
    )
    return device


def get_all_devices(db: Session) -> List[Device]:
    """Retrieves all registered devices."""
    return db.query(Device).all()


def check_and_expire_proposal(db: Session, proposal: ApprovalProposal) -> ApprovalProposal:
    """Checks if a pending proposal has expired and updates state if needed."""
    now = utc_now()
    expires_at = proposal.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if proposal.status == "PENDING" and now > expires_at:
        # Atomic expiration check
        updated = db.query(ApprovalProposal).filter(
            ApprovalProposal.id == proposal.id,
            ApprovalProposal.status == "PENDING"
        ).update({"status": "EXPIRED"}, synchronize_session=False)

        if updated:
            db.commit()
            db.refresh(proposal)
            log_audit_event(
                db=db,
                event_type="PROPOSAL_EXPIRED",
                actor="system",
                approval_id=proposal.id,
                details={"expired_at": now.isoformat(), "original_expiry": expires_at.isoformat()}
            )
    return proposal


def create_action_proposal(db: Session, proposal_in: ProposalCreate) -> ApprovalProposal:
    """
    Validates and stores a new action proposal.
    
    Security controls:
    - Target device must exist and be registered.
    - Action type must be strictly in the allowlist.
    - Computes a deterministic SHA-256 action_binding_hash binding device, action, and arguments.
    - Initial state is ALWAYS hard-coded to PENDING (model outputs cannot approve).
    """
    # 1. Verify device exists
    device = db.query(Device).filter(Device.id == proposal_in.device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{proposal_in.device_id}' is not registered. Register the device before proposing actions."
        )

    # 2. Verify action type
    action = proposal_in.action_type.lower()
    if action not in ALLOWED_ACTION_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown action '{proposal_in.action_type}'. Allowed actions: {sorted(list(ALLOWED_ACTION_TYPES))}"
        )

    now = utc_now()
    expiry_delta = timedelta(seconds=max(10, proposal_in.expiry_seconds or 900))
    expires_at = now + expiry_delta

    binding_hash = compute_action_binding_hash(device.id, action, proposal_in.parameters)

    proposal = ApprovalProposal(
        id=str(uuid.uuid4()),
        device_id=device.id,
        action_type=action,
        parameters_json=json.dumps(proposal_in.parameters or {}),
        risk_assessment=proposal_in.risk_assessment or "Standard human review required",
        action_binding_hash=binding_hash,
        status="PENDING",  # Strictly server-enforced
        created_at=now,
        expires_at=expires_at,
        decision=None,
        decided_at=None,
        decided_by=None,
        decision_reason=None
    )

    db.add(proposal)
    db.commit()
    db.refresh(proposal)

    log_audit_event(
        db=db,
        event_type="PROPOSAL_CREATED",
        actor="ai_service",
        approval_id=proposal.id,
        details={
            "device_id": proposal.device_id,
            "action_type": proposal.action_type,
            "parameters": proposal.parameters,
            "risk_assessment": proposal.risk_assessment,
            "action_binding_hash": binding_hash,
            "expires_at": expires_at.isoformat()
        }
    )
    return proposal


def list_proposals(db: Session, status_filter: Optional[str] = None) -> List[ApprovalProposal]:
    """Lists proposals, expiring any outdated pending proposals."""
    proposals = db.query(ApprovalProposal).order_by(ApprovalProposal.created_at.desc()).all()
    
    # Process expirations
    for p in proposals:
        check_and_expire_proposal(db, p)

    if status_filter:
        target = status_filter.strip().upper()
        proposals = [p for p in proposals if p.status == target]

    return proposals


def get_proposal_by_id(db: Session, approval_id: str) -> ApprovalProposal:
    """Fetches a single proposal by ID and checks expiration."""
    proposal = db.query(ApprovalProposal).filter(ApprovalProposal.id == approval_id).first()
    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval proposal '{approval_id}' not found"
        )
    return check_and_expire_proposal(db, proposal)


def decide_proposal(db: Session, approval_id: str, decision_in: DecisionCreate) -> ApprovalProposal:
    """
    Records a human operator decision (approve or deny) on a pending proposal.
    
    Security controls:
    - Cryptographically validates that the proposal's action and parameters match action_binding_hash.
    - Rejects decision if proposal is expired.
    - Rejects repeated decisions or invalid state transitions (atomic status check).
    - Concurrency-safe: atomic SQL update prevents race conditions across simultaneous requests.
    - Logs decision event immutably to audit table.
    """
    proposal = get_proposal_by_id(db, approval_id)

    # 1. Integrity check: Verify action binding hash
    expected_hash = compute_action_binding_hash(proposal.device_id, proposal.action_type, proposal.parameters)
    if proposal.action_binding_hash != expected_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Security integrity violation: Proposal parameters do not match action binding hash."
        )

    # 2. Expiry check
    if proposal.status == "EXPIRED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot decide proposal: this proposal has expired"
        )

    # 3. State transition check
    if proposal.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid state transition: Proposal is already {proposal.status}. Repeated decisions are rejected."
        )

    clean_decision = decision_in.decision.lower()
    if clean_decision not in {"approve", "deny"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Decision must be either 'approve' or 'deny'"
        )

    now = utc_now()
    new_status = "APPROVED" if clean_decision == "approve" else "DENIED"

    # 4. Concurrency-safe atomic state transition:
    # Only transitions if the record is still in PENDING state in the database
    rows_updated = db.query(ApprovalProposal).filter(
        ApprovalProposal.id == approval_id,
        ApprovalProposal.status == "PENDING"
    ).update({
        ApprovalProposal.decision: clean_decision,
        ApprovalProposal.status: new_status,
        ApprovalProposal.decided_at: now,
        ApprovalProposal.decided_by: decision_in.decided_by or "local_human_operator",
        ApprovalProposal.decision_reason: decision_in.reason
    }, synchronize_session=False)

    if rows_updated == 0:
        db.rollback()
        refreshed = get_proposal_by_id(db, approval_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid state transition: Proposal is already {refreshed.status}. Repeated decisions are rejected."
        )

    # Step 1: Synchronize linked subtask states & dependency readiness
    from models import SubTask, TaskPlan
    from schemas import SubTaskStatus, TaskPlanStatus

    linked_subtasks = db.query(SubTask).filter(SubTask.proposal_id == approval_id).all()
    for st in linked_subtasks:
        plan = db.query(TaskPlan).filter(TaskPlan.id == st.plan_id).first()
        plan_subtasks_by_id = {s.id: s for s in plan.subtasks} if plan else {}

        if new_status == "APPROVED":
            # A subtask can become READY only when all required dependencies are COMPLETED
            # and its required approval has been granted.
            # Approved actions must never become COMPLETED merely through approval.
            deps = st.dependencies
            all_deps_completed = True
            for dep_id in deps:
                dep = plan_subtasks_by_id.get(dep_id)
                if not dep or dep.status != SubTaskStatus.COMPLETED.value:
                    all_deps_completed = False
                    break

            if all_deps_completed:
                old_status = st.status
                st.status = SubTaskStatus.READY.value
                stage_audit_event(
                    db=db,
                    event_type="SUBTASK_STATE_CHANGED",
                    actor=decision_in.decided_by or "local_human_operator",
                    approval_id=approval_id,
                    details={
                        "plan_id": st.plan_id,
                        "subtask_id": st.id,
                        "title": st.title,
                        "old_status": old_status,
                        "new_status": SubTaskStatus.READY.value,
                        "reason": "Proposal approved and all dependencies satisfied"
                    }
                )
            else:
                # Dependencies remain uncompleted: subtask stays in PENDING / WAITING_APPROVAL
                pass

            if plan and plan.status == TaskPlanStatus.PENDING_APPROVAL.value:
                any_pending_proposals = any(
                    s.proposal_id and db.query(ApprovalProposal).filter(
                        ApprovalProposal.id == s.proposal_id,
                        ApprovalProposal.status == "PENDING"
                    ).first() is not None
                    for s in plan.subtasks
                )
                if not any_pending_proposals:
                    plan.status = TaskPlanStatus.IN_PROGRESS.value

        elif new_status == "DENIED":
            old_status = st.status
            st.status = SubTaskStatus.FAILED.value
            stage_audit_event(
                db=db,
                event_type="SUBTASK_STATE_CHANGED",
                actor=decision_in.decided_by or "local_human_operator",
                approval_id=approval_id,
                details={
                    "plan_id": st.plan_id,
                    "subtask_id": st.id,
                    "title": st.title,
                    "old_status": old_status,
                    "new_status": SubTaskStatus.FAILED.value,
                    "reason": "Proposal denied by operator"
                }
            )
            if plan:
                plan.status = TaskPlanStatus.FAILED.value

    db.commit()
    db.refresh(proposal)

    log_audit_event(
        db=db,
        event_type="DECISION_RECORDED",
        actor=proposal.decided_by,
        approval_id=proposal.id,
        details={
            "decision": clean_decision,
            "new_status": new_status,
            "reason": decision_in.reason,
            "action_binding_hash": proposal.action_binding_hash,
            "decided_at": now.isoformat()
        }
    )
    return proposal


def attempt_execution(db: Session, approval_id: str) -> None:
    """
    Handles POST /actions/execute/{approval_id}.
    
    CRITICAL SECURITY ENFORCEMENT:
    Execution is strictly disabled in Phase 2 for ALL proposal states (PENDING, APPROVED, DENIED, EXPIRED).
    Always logs the execution attempt in the audit table and returns HTTP 501 Not Implemented.
    """
    proposal = db.query(ApprovalProposal).filter(ApprovalProposal.id == approval_id).first()
    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval proposal '{approval_id}' not found"
        )

    # Log the attempt in the audit store
    log_audit_event(
        db=db,
        event_type="EXECUTION_ATTEMPTED_BLOCKED",
        actor="client",
        approval_id=proposal.id,
        details={
            "proposal_status": proposal.status,
            "action_binding_hash": proposal.action_binding_hash,
            "reason": "Execution remains disabled until Phase 3 authentication, device credentials, and execution-time checks are implemented."
        }
    )

    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Action execution is disabled. The Phase 2 Approval Gateway strictly stages, "
            "validates, and audits proposals. Execution will remain disabled until device credentials, "
            "action-bound authorization signatures, replay protection, and execution-time checks "
            "are established in Phase 3."
        )
    )
