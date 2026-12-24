"""
Genesis Shadow — Phase 2: Central Backend and Approval Gateway.

IMPORTANT SECURITY NOTICE:
- This is a local development prototype intended for localhost loopback binding (127.0.0.1) ONLY.
- It is NOT secure for remote use and MUST NOT be exposed to the local network or internet.
- Device registration is for local development identification and is NOT cryptographic authentication.
- Execution of actions is intentionally disabled (returns HTTP 501).
- All device-changing actions require explicit human approval via the Approval Gateway.
- Model-generated approval flags cannot bypass human approval or trigger execution.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from database import get_db, init_db
from auth import verify_api_token
from config import get_server_config, ALLOWED_CORS_ORIGINS
from models import Device, ApprovalProposal, ApprovalAudit, Conversation, TaskPlan, utc_now
from schemas import (
    DeviceCreate,
    DeviceResponse,
    ProposalCreate,
    ProposalResponse,
    DecisionCreate,
    AuditLogResponse,
    HealthResponse,
    TelemetrySnapshotCreate,
    TelemetrySnapshotResponse,
    TelemetryExplanation,
    ConversationCreate,
    ConversationResponse,
    ConversationMessageCreate,
    ConversationMessageResponse,
    ConversationTurnResponse,
    PersonalMemoryCreate,
    PersonalMemoryResponse,
    PersonalMemorySuggestionCreate,
    PersonalMemoryCorrection,
    MemoryConflictResolution,
    MemoryConflictPair,
    TaskPlanRequest,
    TaskPlanResponse,
    SubTaskResponse,
    ResourceCapabilityAssessment,
    ContextPreviewRequest,
    ContextPreviewResponse,
)
import task_service
import approval_service
import telemetry_service
import memory_service
import local_llm_client
import capability_service
import context_assembly_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initializes local SQLite database tables and validates network boundaries on startup."""
    get_server_config()
    init_db()
    yield


app = FastAPI(
    title="Genesis Shadow — Approval Gateway",
    description=(
        "Local orchestration hub and security approval gateway. "
        "Strictly enforces human-in-the-loop approvals before any state-changing device actions."
    ),
    version="0.2.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Transforms request validation errors into HTTP 400 Bad Request
    with clear error messages for invalid action types, device types, or payloads.
    """
    errors = exc.errors()
    first_error = errors[0] if errors else {}
    raw_msg = str(first_error.get("msg", "Validation error"))
    # In Pydantic v2, custom ValueError messages in field_validator can have prefix "Value error, "
    clean_msg = raw_msg.replace("Value error, ", "").strip()
    loc = ": ".join(str(x) for x in first_error.get("loc", []))
    detail = f"{loc}: {clean_msg}" if loc else clean_msg
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": detail, "message": clean_msg}
    )


@app.get("/", response_model=HealthResponse)
@app.get("/health", response_model=HealthResponse)
def get_service_health():
    """
    Service health and version check.
    
    Verifies that the Approval Gateway service is running on the local loopback interface.
    """
    return HealthResponse(
        status="healthy",
        service="genesis-shadow-approval-gateway",
        version="0.2.0",
        timestamp=utc_now()
    )


@app.post("/devices", response_model=DeviceResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def register_device(device_in: DeviceCreate, db: Session = Depends(get_db)):
    """
    Development device registration.
    
    CRITICAL NOTICE:
    Device registration assigns a server-generated ID for tracking during development.
    It DOES NOT provide cryptographic authentication or secure authorization.
    """
    device = approval_service.register_new_device(db, device_in)
    return device


@app.get("/devices", response_model=List[DeviceResponse], dependencies=[Depends(verify_api_token)])
def list_devices(db: Session = Depends(get_db)):
    """Lists all registered development devices."""
    return approval_service.get_all_devices(db)


@app.post("/actions/propose", response_model=ProposalResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def propose_action(proposal_in: ProposalCreate, db: Session = Depends(get_db)):
    """
    Validates and stores an action proposal in PENDING state.
    
    Allowed action types:
    - get_system_status
    - launch_app
    - list_selected_folder
    - create_file
    
    Unknown actions or unregistered devices are strictly rejected.
    Client-supplied approval states are ignored; the server always initializes status to PENDING.
    """
    proposal = approval_service.create_action_proposal(db, proposal_in)
    return proposal


@app.get("/approvals", response_model=List[ProposalResponse], dependencies=[Depends(verify_api_token)])
def list_approvals(status: Optional[str] = None, db: Session = Depends(get_db)):
    """
    Lists action proposals and decisions.
    
    Automatically checks and marks expired proposals as EXPIRED.
    Can be filtered by status (PENDING, APPROVED, DENIED, EXPIRED).
    """
    return approval_service.list_proposals(db, status_filter=status)


@app.post("/approvals/{approval_id}/decide", response_model=ProposalResponse, dependencies=[Depends(verify_api_token)])
def decide_approval(approval_id: str, decision_in: DecisionCreate, db: Session = Depends(get_db)):
    """
    Approve or deny a pending action proposal.
    
    Enforces:
    - Only PENDING proposals can be decided.
    - Expired proposals cannot be decided.
    - Repeated decisions are rejected.
    - Every decision is recorded immutably in the local audit log.
    """
    return approval_service.decide_proposal(db, approval_id, decision_in)


@app.post("/actions/execute/{approval_id}", dependencies=[Depends(verify_api_token)])
def execute_action(approval_id: str, db: Session = Depends(get_db)):
    """
    Disabled Execution Endpoint (HTTP 501 Not Implemented).
    
    SECURITY ARCHITECTURE RULE:
    Execution remains disabled in Phase 2 even if approved.
    Full execution requires Phase 3 authentication, device credentials,
    action-bound authorization signatures, replay protection, and execution-time checks.
    """
    approval_service.attempt_execution(db, approval_id)


@app.get("/audit", response_model=List[AuditLogResponse], dependencies=[Depends(verify_api_token)])
def list_audit_logs(db: Session = Depends(get_db)):
    """
    Retrieves immutable audit event history for inspections and tests.
    """
    return db.query(ApprovalAudit).order_by(ApprovalAudit.timestamp.desc()).all()


# Conversational API and explicit personal memory

@app.post("/conversations", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def create_conversation(conversation_in: ConversationCreate, db: Session = Depends(get_db)):
    """Create conversation metadata; message retention defaults to off."""
    return memory_service.create_conversation(db, conversation_in)


@app.get("/conversations", response_model=List[ConversationResponse], dependencies=[Depends(verify_api_token)])
def list_conversations(db: Session = Depends(get_db)):
    return memory_service.list_conversations(db)


@app.post("/conversations/{conversation_id}/messages", response_model=ConversationTurnResponse, dependencies=[Depends(verify_api_token)])
def send_conversation_message(conversation_id: str, message_in: ConversationMessageCreate, db: Session = Depends(get_db)):
    """Accept text and persist it only for an explicitly opted-in conversation."""
    stored, reply = memory_service.add_message(db, conversation_id, message_in)
    return ConversationTurnResponse(conversation_id=conversation_id, stored=stored, reply=reply)


@app.get("/conversations/{conversation_id}/messages", response_model=List[ConversationMessageResponse], dependencies=[Depends(verify_api_token)])
def list_conversation_messages(conversation_id: str, db: Session = Depends(get_db)):
    return memory_service.list_messages(db, conversation_id)


@app.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_api_token)])
def remove_conversation(conversation_id: str, db: Session = Depends(get_db)):
    memory_service.delete_conversation(db, conversation_id)


@app.post("/memories", response_model=PersonalMemoryResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def save_personal_memory(memory_in: PersonalMemoryCreate, db: Session = Depends(get_db)):
    """Save only when the request explicitly confirms user approval."""
    return memory_service.save_memory(db, memory_in)


@app.post("/memories/suggest", response_model=PersonalMemoryResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def stage_personal_memory(memory_in: PersonalMemorySuggestionCreate, db: Session = Depends(get_db)):
    """Stage a user-submitted candidate. Staged content is excluded from model context."""
    return memory_service.stage_memory(db, memory_in)


@app.get("/memories", response_model=List[PersonalMemoryResponse], dependencies=[Depends(verify_api_token)])
def list_personal_memories(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = None,
    db: Session = Depends(get_db),
):
    # Approved is the default view; pending suggestions are visible with status_filter=STAGED_FOR_APPROVAL.
    return memory_service.list_memories(db, status_filter=status_filter or "APPROVED", category_filter=category)


@app.get("/memories/conflicts", response_model=List[MemoryConflictPair], dependencies=[Depends(verify_api_token)])
def list_personal_memory_conflicts(db: Session = Depends(get_db)):
    return memory_service.list_memory_conflicts(db)


@app.get("/memories/{memory_id}", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def get_personal_memory(memory_id: str, db: Session = Depends(get_db)):
    """Retrieve one memory record by identifier."""
    return memory_service.get_memory(db, memory_id)


@app.post("/memories/{memory_id}/approve", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def approve_personal_memory(memory_id: str, db: Session = Depends(get_db)):
    return memory_service.approve_memory(db, memory_id)


@app.post("/memories/{memory_id}/reject", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def reject_personal_memory(memory_id: str, db: Session = Depends(get_db)):
    return memory_service.reject_memory(db, memory_id)


@app.post("/memories/{memory_id}/archive", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def archive_personal_memory(memory_id: str, db: Session = Depends(get_db)):
    return memory_service.archive_memory(db, memory_id)


@app.put("/memories/{memory_id}", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def correct_personal_memory(
    memory_id: str,
    correction: PersonalMemoryCorrection,
    db: Session = Depends(get_db),
):
    return memory_service.correct_memory(db, memory_id, correction)


@app.post("/memories/{memory_id}/resolve", response_model=PersonalMemoryResponse, dependencies=[Depends(verify_api_token)])
def resolve_personal_memory_conflict(
    memory_id: str,
    resolution: MemoryConflictResolution,
    db: Session = Depends(get_db),
):
    return memory_service.resolve_memory_conflict(db, memory_id, resolution)


@app.delete("/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_api_token)])
def remove_personal_memory(memory_id: str, db: Session = Depends(get_db)):
    memory_service.delete_memory(db, memory_id)


# Local Language Model Status Endpoint

@app.get("/llm/status", dependencies=[Depends(verify_api_token)])
def get_local_llm_status():
    """
    Returns the status of the local language model.
    Confirms loopback-only binding and that external networking is disabled.
    """
    return local_llm_client.check_local_llm_status()


# Windows Telemetry & AI Diagnostic Endpoints

@app.post("/devices/{device_id}/telemetry", response_model=TelemetrySnapshotResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def submit_device_telemetry(
    device_id: str,
    snapshot_in: TelemetrySnapshotCreate,
    db: Session = Depends(get_db)
):
    """
    Receives and validates a diagnostic system snapshot from a registered device agent.
    Performs strict schema validation, stores the record, and appends to the audit ledger.
    """
    return telemetry_service.record_telemetry_snapshot(db, device_id, snapshot_in)


@app.get("/devices/{device_id}/telemetry/latest", response_model=TelemetrySnapshotResponse, dependencies=[Depends(verify_api_token)])
def get_latest_device_telemetry(
    device_id: str,
    db: Session = Depends(get_db)
):
    """
    Retrieves the most recent validated diagnostic snapshot recorded for this device.
    """
    return telemetry_service.get_latest_telemetry(db, device_id)


@app.get("/devices/{device_id}/telemetry/explain", response_model=TelemetryExplanation, dependencies=[Depends(verify_api_token)])
def explain_device_status(
    device_id: str,
    db: Session = Depends(get_db)
):
    """
    AI Diagnostic Explanation:
    Translates raw hardware metrics (CPU, RAM, disk, battery, uptime) into an insightful,
    natural-language explanation of laptop performance, bottlenecks, and health status.
    """
    return telemetry_service.explain_device_telemetry(db, device_id)


@app.get("/devices/{device_id}/capability", response_model=ResourceCapabilityAssessment, dependencies=[Depends(verify_api_token)])
def get_device_capability(
    device_id: str,
    db: Session = Depends(get_db)
):
    """
    Resource Capability Assessment:
    Evaluates trusted Windows telemetry to assess whether a proposed workload
    is suitable for the current machine (NORMAL, LIGHTWEIGHT, DEFERRED, INSUFFICIENT_DATA).
    """
    return capability_service.evaluate_device_capability(db, device_id)




# Task Intelligence Engine Endpoints

@app.post("/tasks/plan", response_model=TaskPlanResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_api_token)])
def generate_task_plan(request_in: TaskPlanRequest, db: Session = Depends(get_db)):
    """
    Decomposes a user goal into structured, trackable subtasks,
    resolves dependencies, calculates deterministic risk, and auto-stages approval proposals.
    """
    return task_service.create_task_plan(db, request_in)


@app.get("/tasks/plans", response_model=List[TaskPlanResponse], dependencies=[Depends(verify_api_token)])
def list_task_plans(
    status: Optional[str] = None,
    risk: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """Lists task plans with optional status and risk filters."""
    return task_service.list_task_plans(db, status_filter=status, risk_filter=risk, limit=limit)


@app.get("/tasks/plans/{plan_id}", response_model=TaskPlanResponse, dependencies=[Depends(verify_api_token)])
def get_task_plan(plan_id: str, db: Session = Depends(get_db)):
    """Retrieves details of a specific task plan including subtasks and linked approval proposals."""
    return task_service.get_task_plan_by_id(db, plan_id)


@app.post("/tasks/plans/{plan_id}/cancel", response_model=TaskPlanResponse, dependencies=[Depends(verify_api_token)])
def cancel_task_plan(plan_id: str, db: Session = Depends(get_db)):
    """
    Cancels a task plan and expires any linked pending proposals,
    preserving historical decisions and immutable audit logs.
    """
    return task_service.cancel_task_plan(db, plan_id)


# Context Assembly & Prompt Budget Endpoints

@app.post("/context/preview", response_model=ContextPreviewResponse, dependencies=[Depends(verify_api_token)])
def preview_assembled_context(request_in: ContextPreviewRequest, db: Session = Depends(get_db)):
    """
    Deterministic context assembly and prompt budget preview.
    Assembles multi-source context (approved memories, active tasks, pending proposals,
    and opted-in conversation history) and reports character budget accounting.
    Strictly read-only: does NOT invoke language models or persist prompts.
    """
    if request_in.conversation_id:
        conv = db.query(Conversation).filter(Conversation.id == request_in.conversation_id).first()
        if conv is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation '{request_in.conversation_id}' not found",
            )
    if request_in.task_plan_id:
        plan = db.query(TaskPlan).filter(TaskPlan.id == request_in.task_plan_id).first()
        if plan is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"TaskPlan '{request_in.task_plan_id}' not found",
            )

    budget_config = context_assembly_service.ContextBudgetConfig(
        max_total_chars=request_in.max_total_chars or 4000
    )
    result = context_assembly_service.assemble_context(
        db=db,
        query=request_in.query,
        conversation_id=request_in.conversation_id,
        task_plan_id=request_in.task_plan_id,
        system_instruction=request_in.system_instruction,
        budget_config=budget_config,
    )
    return result.to_preview_response()




if __name__ == "__main__":
    import uvicorn
    # Enforce loopback binding: 127.0.0.1 ONLY (never 0.0.0.0)
    server_cfg = get_server_config()
    print(f"Starting Genesis Shadow Approval Gateway on {server_cfg['host']}:{server_cfg['port']} (Loopback only)...")
    uvicorn.run("main:app", host=server_cfg["host"], port=server_cfg["port"], reload=True)
