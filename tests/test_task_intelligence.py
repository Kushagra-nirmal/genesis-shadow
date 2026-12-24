"""
Comprehensive automated tests for Genesis Shadow Task Intelligence Engine (Phase 1).

Covers:
1. Valid multi-step task decomposition and DAG resolution.
2. Invalid JSON and malformed model output (graceful HTTP 422 error & 503 on offline).
3. Unknown action types rejected against ALLOWED_ACTION_TYPES.
4. Shell-command and PowerShell injection attempts in launch_app.
5. File path traversal and executable extensions rejected in create_file.
6. Missing, self-, and cyclic dependencies rejected (cycle detection).
7. Empty approved-memory context handled cleanly.
8. Unapproved memory exclusion (privacy fence).
9. Correct proposal creation and SHA-256 action binding hash.
10. Transaction rollback after proposal creation failure.
11. Cancellation of pending proposals (POST /tasks/plans/{id}/cancel).
12. Preservation of approved proposals and audit history upon plan cancellation.
13. Get and List task plans with filters.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base, get_db
from main import app
from models import (
    Device,
    ApprovalProposal,
    ApprovalAudit,
    PersonalMemory,
    TaskPlan,
    SubTask,
    utc_now
)
from schemas import (
    TaskPlanStatus,
    SubTaskStatus,
    TaskIntent,
    RiskLevel
)
from approval_service import compute_action_binding_hash
import local_llm_client
import task_service


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    """Provides an isolated database session and temp workspace for each test."""
    workspace_dir = tmp_path / "test_workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("GENESIS_WORKSPACE_DIR", str(workspace_dir))

    db_file = tmp_path / "test_task_intelligence.db"
    test_db_url = f"sqlite:///{db_file}"
    engine = create_engine(test_db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

    # Apply database-level append-only triggers on approval_audits
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_update
            BEFORE UPDATE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: UPDATE operations are strictly prohibited');
            END;
        """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
            BEFORE DELETE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: DELETE operations are strictly prohibited');
            END;
        """))
        conn.commit()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal, engine
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def client(test_db):
    """Provides a TestClient using the isolated database fixture."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def registered_device(client):
    """Registers an active Windows device for proposal actions."""
    payload = {
        "device_name": "Developer Precision Workstation",
        "device_type": "windows"
    }
    resp = client.post("/devices", json=payload)
    assert resp.status_code == 201
    return resp.json()["device_id"]


# --- Test 1: Valid Multi-Step Task Decomposition & DAG Resolution ---

def test_valid_multistep_task_decomposition_and_dag(client, registered_device, test_db, monkeypatch):
    """
    Verifies valid multi-step task decomposition into a DAG,
    temporary step_ids resolved to database UUIDs, and proper database persistence.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Audit workspace and collect performance telemetry",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Check system metrics",
                "description": "Collect current CPU and RAM metrics",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "System status telemetry captured",
                "action_type": "get_system_status",
                "parameters": {}
            },
            {
                "step_id": "step_2",
                "title": "Inspect project directory",
                "description": "List files in the project workspace",
                "priority": "NORMAL",
                "dependencies": ["step_1"],
                "completion_criteria": "Folder file list returned",
                "action_type": "list_selected_folder",
                "parameters": {"folder_path": "projects/my_app"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    request_payload = {
        "goal": "Audit my project folder and check system status",
        "device_id": registered_device
    }

    response = client.post("/tasks/plan", json=request_payload)
    assert response.status_code == 201
    data = response.json()

    assert data["goal"] == request_payload["goal"]
    assert data["intent"] == "ACTIONABLE"
    assert data["risk_level"] == "LOW_RISK"
    assert data["status"] == "IN_PROGRESS"
    assert len(data["subtasks"]) == 2

    st1 = next(s for s in data["subtasks"] if s["order_index"] == 0)
    st2 = next(s for s in data["subtasks"] if s["order_index"] == 1)

    assert st1["action_type"] == "get_system_status"
    assert st1["dependencies"] == []
    assert st2["action_type"] == "list_selected_folder"
    # Verify temporary 'step_1' was resolved to st1's real UUID
    assert st2["dependencies"] == [st1["id"]]

    # Verify database persistence
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        plan_in_db = db.query(TaskPlan).filter(TaskPlan.id == data["id"]).first()
        assert plan_in_db is not None
        assert len(plan_in_db.subtasks) == 2


# --- Test 2: Invalid JSON and Malformed Model Output ---

def test_invalid_json_model_output_returns_422(client, registered_device, monkeypatch):
    """Verifies that non-JSON or corrupted model output returns HTTP 422 Unprocessable Entity."""
    corrupted_outputs = [
        "I am an AI assistant and I think you should clean your disk.",
        "```json\n{\"intent\": \"ACTIONABLE\", \"summary\": broken json",
        "{\"intent\": \"INVALID_INTENT_VALUE\", \"summary\": 12345}"
    ]

    for bad_output in corrupted_outputs:
        monkeypatch.setattr(
            local_llm_client,
            "query_local_llm",
            lambda prompt, memories=None, system_instruction=None, out=bad_output: (True, out)
        )

        response = client.post("/tasks/plan", json={"goal": "Check stuff", "device_id": registered_device})
        assert response.status_code == 422
        assert "Model generated invalid task plan structure" in response.json()["detail"]

    # Verify offline LLM returns HTTP 503
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (False, "")
    )
    resp_503 = client.post("/tasks/plan", json={"goal": "Check stuff", "device_id": registered_device})
    assert resp_503.status_code == 503
    assert "offline or unavailable" in resp_503.json()["detail"].lower()


# --- Test 3: Unknown Action Types Rejected ---

def test_unknown_action_type_rejected(client, registered_device, monkeypatch):
    """Verifies that action types outside the ALLOWED_ACTION_TYPES whitelist are rejected with 422."""
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Perform forbidden system wipe",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Wipe files",
                "description": "Delete all root files",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "Files wiped",
                "action_type": "delete_all_files",
                "parameters": {"path": "/"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    response = client.post("/tasks/plan", json={"goal": "Wipe files", "device_id": registered_device})
    assert response.status_code == 422
    assert "unknown action 'delete_all_files'" in response.json()["detail"]


# --- Test 4: Shell-Command and PowerShell Injection Rejected ---

def test_shell_command_injection_rejected(client, registered_device, monkeypatch):
    """Verifies that shell commands, interpreters, and arbitrary command execution in launch_app are blocked."""
    forbidden_apps = [
        "powershell",
        "powershell.exe",
        "cmd",
        "cmd.exe",
        "bash",
        "python",
        "calc.exe && dir",
        "explorer; powershell -Command Get-Process"
    ]

    for bad_app in forbidden_apps:
        mock_llm_output = json.dumps({
            "intent": "ACTIONABLE",
            "summary": "Execute shell script",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": [
                {
                    "step_id": "step_1",
                    "title": "Run shell",
                    "description": "Invoking command shell",
                    "priority": "HIGH",
                    "dependencies": [],
                    "completion_criteria": "Executed",
                    "action_type": "launch_app",
                    "parameters": {"app_name": bad_app}
                }
            ]
        })

        monkeypatch.setattr(
            local_llm_client,
            "query_local_llm",
            lambda prompt, memories=None, system_instruction=None, out=mock_llm_output: (True, out)
        )

        response = client.post("/tasks/plan", json={"goal": "Run command", "device_id": registered_device})
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "Shell" in detail or "Invalid app name" in detail or "rejected" in detail


# --- Test 5: File Path Traversal & Executable Extensions Rejected ---

def test_file_path_traversal_and_forbidden_extensions_rejected(client, registered_device, monkeypatch):
    """Verifies that path traversal ('..') and executable file creation (.exe, .bat, .ps1) are blocked."""
    forbidden_files = [
        "../../Windows/System32/drivers/etc/hosts",
        "scripts/run_payload.exe",
        "tools/deploy.bat",
        "setup.ps1",
        "autorun.cmd"
    ]

    for bad_file in forbidden_files:
        mock_llm_output = json.dumps({
            "intent": "ACTIONABLE",
            "summary": "Create file on system",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": [
                {
                    "step_id": "step_1",
                    "title": "Write file",
                    "description": "Writing configuration",
                    "priority": "HIGH",
                    "dependencies": [],
                    "completion_criteria": "File written",
                    "action_type": "create_file",
                    "parameters": {"file_path": bad_file, "content": "test payload"}
                }
            ]
        })

        monkeypatch.setattr(
            local_llm_client,
            "query_local_llm",
            lambda prompt, memories=None, system_instruction=None, out=mock_llm_output: (True, out)
        )

        response = client.post("/tasks/plan", json={"goal": "Write file", "device_id": registered_device})
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "traversal" in detail.lower() or "forbidden" in detail.lower() or "rejected" in detail.lower()


# --- Test 6: Missing, Self, and Cyclic Dependencies Rejected ---

def test_missing_and_cyclic_dependencies_rejected(client, registered_device, monkeypatch):
    """Verifies that missing dependencies, self-dependencies, and cyclic dependency graphs are rejected."""
    # Case A: Missing dependency
    missing_dep_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Broken graph",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "First step",
                "description": "Initial step",
                "priority": "NORMAL",
                "dependencies": ["non_existent_step_99"],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, missing_dep_output)
    )
    resp = client.post("/tasks/plan", json={"goal": "Broken graph", "device_id": registered_device})
    assert resp.status_code == 422
    assert "references unknown step" in resp.json()["detail"]

    # Case B: Self-dependency
    self_dep_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Self cycle",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "First step",
                "description": "Initial step",
                "priority": "NORMAL",
                "dependencies": ["step_1"],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {}
            }
        ]
    })
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, self_dep_output)
    )
    resp = client.post("/tasks/plan", json={"goal": "Self cycle", "device_id": registered_device})
    assert resp.status_code == 422
    assert "depends on itself" in resp.json()["detail"]

    # Case C: 2-node cycle (step_1 <-> step_2)
    cycle_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Cyclic graph",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Step 1",
                "description": "Step 1 desc",
                "priority": "NORMAL",
                "dependencies": ["step_2"],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {}
            },
            {
                "step_id": "step_2",
                "title": "Step 2",
                "description": "Step 2 desc",
                "priority": "NORMAL",
                "dependencies": ["step_1"],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {}
            }
        ]
    })
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, cycle_output)
    )
    resp = client.post("/tasks/plan", json={"goal": "Cyclic graph", "device_id": registered_device})
    assert resp.status_code == 422
    assert "cycle detected" in resp.json()["detail"].lower()


# --- Test 7: Empty Approved-Memory Context Handled Cleanly ---

def test_empty_approved_memory_context_handled_cleanly(client, registered_device, monkeypatch):
    """Verifies that planning functions normally when the user has zero stored memories."""
    captured_prompt = None

    def capture_query(prompt, memories=None, system_instruction=None):
        nonlocal captured_prompt
        captured_prompt = prompt
        return True, json.dumps({
            "intent": "INQUIRY",
            "summary": "Informational status check",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": [
                {
                    "step_id": "step_1",
                    "title": "Check status",
                    "description": "Telemetry inspection",
                    "priority": "NORMAL",
                    "dependencies": [],
                    "completion_criteria": "Telemetry inspected",
                    "action_type": "get_system_status",
                    "parameters": {}
                }
            ]
        })

    monkeypatch.setattr(local_llm_client, "query_local_llm", capture_query)

    response = client.post("/tasks/plan", json={"goal": "Check system", "device_id": registered_device})
    assert response.status_code == 201
    assert captured_prompt is not None
    # Verify no bogus memory entries were included
    assert "User-approved background facts" not in captured_prompt


# --- Test 8: Unapproved Memory Exclusion (Privacy Fence) ---

def test_unapproved_memory_exclusion_privacy_fence(client, registered_device, test_db, monkeypatch):
    """
    Verifies that only explicitly approved personal memories are injected into
    the LLM context, and other data sources are strictly excluded.
    """
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        # Add an explicitly approved memory
        db.add(PersonalMemory(
            id=str(uuid.uuid4()),
            content="User prefers Python and dark mode.",
            created_at=utc_now()
        ))
        db.add(PersonalMemory(
            id=str(uuid.uuid4()),
            content="User prefers Python and dark mode; this is staged.",
            status="STAGED_FOR_APPROVAL",
            created_at=utc_now()
        ))
        db.commit()

    captured_prompt = None
    captured_memories = None

    def capture_query(prompt, memories=None, system_instruction=None):
        nonlocal captured_prompt, captured_memories
        captured_prompt = prompt
        captured_memories = memories
        return True, json.dumps({
            "intent": "ACTIONABLE",
            "summary": "Check status with user preferences",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": []
        })

    monkeypatch.setattr(local_llm_client, "query_local_llm", capture_query)

    response = client.post("/tasks/plan", json={"goal": "What are my preferences?", "device_id": registered_device})
    assert response.status_code == 201

    assert captured_memories is not None
    assert "User prefers Python and dark mode." in captured_memories
    assert not any("this is staged" in memory for memory in captured_memories)
    assert "User-approved background facts" in captured_prompt
    assert "- User prefers Python and dark mode." in captured_prompt


# --- Test 9: Proposal Creation & SHA-256 Action Binding Hash ---

def test_proposal_creation_and_action_binding_hash(client, registered_device, test_db, monkeypatch):
    """
    Verifies that consequential subtasks (create_file, launch_app) automatically stage
    an ApprovalProposal in PENDING status with a deterministic SHA-256 action_binding_hash.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Create deployment configuration file",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create config",
                "description": "Generate application configuration",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "Config file created",
                "action_type": "create_file",
                "parameters": {
                    "file_path": "configs/app_config.json",
                    "content": "{\"env\": \"production\"}"
                }
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    response = client.post("/tasks/plan", json={
        "goal": "Create production config",
        "device_id": registered_device
    })
    assert response.status_code == 201
    data = response.json()

    assert data["risk_level"] == "CONSEQUENTIAL"
    assert data["status"] == "PENDING_APPROVAL"
    assert len(data["subtasks"]) == 1

    subtask = data["subtasks"][0]
    assert subtask["requires_approval"] is True
    assert subtask["proposal_id"] is not None

    # Verify proposal in database
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        proposal = db.query(ApprovalProposal).filter(ApprovalProposal.id == subtask["proposal_id"]).first()
        assert proposal is not None
        assert proposal.status == "PENDING"
        assert proposal.device_id == registered_device
        assert proposal.action_type == "create_file"

        # Verify cryptographic action binding hash
        expected_hash = compute_action_binding_hash(
            device_id=registered_device,
            action_type="create_file",
            parameters=subtask["parameters"]
        )
        assert proposal.action_binding_hash == expected_hash


# --- Test 10: Atomic Rollback on Proposal Creation Failure ---

def test_atomic_transaction_rollback_on_failure(client, registered_device, test_db, monkeypatch):
    """
    Verifies atomic transaction boundary: if proposal creation fails mid-transaction,
    no partial TaskPlan, SubTask, or ApprovalProposal records remain in the database.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Launch target app",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Launch notepad",
                "description": "Open editor",
                "priority": "NORMAL",
                "dependencies": [],
                "completion_criteria": "Editor open",
                "action_type": "launch_app",
                "parameters": {"app_name": "notepad"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    # Force proposal creation to fail
    def failing_create_proposal(*args, **kwargs):
        raise RuntimeError("Simulated transient database/crypto failure during proposal creation")

    import approval_service
    monkeypatch.setattr(approval_service, "create_action_proposal", failing_create_proposal)

    with pytest.raises(RuntimeError, match="Simulated transient database/crypto failure"):
        client.post("/tasks/plan", json={"goal": "Open notepad", "device_id": registered_device})

    # Verify complete database cleanliness
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        assert db.query(TaskPlan).count() == 0
        assert db.query(SubTask).count() == 0
        assert db.query(ApprovalProposal).count() == 0


# --- Test 11: Cancellation of Pending Proposals ---

def test_cancel_task_plan_expires_pending_proposals(client, registered_device, test_db, monkeypatch):
    """
    Verifies that calling POST /tasks/plans/{plan_id}/cancel marks the plan and subtasks CANCELLED,
    and transitions linked PENDING proposals to EXPIRED with audit log entry.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Create work document",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create document",
                "description": "Create document file",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "File ready",
                "action_type": "create_file",
                "parameters": {"file_path": "docs/notes.txt", "content": "Hello"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    # Create plan
    resp = client.post("/tasks/plan", json={"goal": "Make notes", "device_id": registered_device})
    assert resp.status_code == 201
    plan_id = resp.json()["id"]
    proposal_id = resp.json()["subtasks"][0]["proposal_id"]

    # Cancel plan
    cancel_resp = client.post(f"/tasks/plans/{plan_id}/cancel")
    assert cancel_resp.status_code == 200
    cancel_data = cancel_resp.json()

    assert cancel_data["status"] == "CANCELLED"
    assert cancel_data["subtasks"][0]["status"] == "CANCELLED"

    # Verify linked proposal transitioned to EXPIRED
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        prop = db.query(ApprovalProposal).filter(ApprovalProposal.id == proposal_id).first()
        assert prop.status == "EXPIRED"

        # Verify audit records exist for expiration and plan cancellation
        audits = db.query(ApprovalAudit).order_by(ApprovalAudit.timestamp.asc()).all()
        event_types = [a.event_type for a in audits]
        assert "PROPOSAL_EXPIRED" in event_types
        assert "TASK_PLAN_CANCELLED" in event_types


# --- Test 12: Preservation of Approved Decisions on Cancellation ---

def test_cancel_task_plan_preserves_approved_proposals(client, registered_device, test_db, monkeypatch):
    """
    Verifies that cancelling a plan does NOT overwrite proposals that were already APPROVED or DENIED,
    maintaining the immutable decision history.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Launch authorized tool",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Launch tool",
                "description": "Start tool",
                "priority": "NORMAL",
                "dependencies": [],
                "completion_criteria": "Tool running",
                "action_type": "launch_app",
                "parameters": {"app_name": "notepad"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    # Create plan
    resp = client.post("/tasks/plan", json={"goal": "Launch tool", "device_id": registered_device})
    assert resp.status_code == 201
    plan_id = resp.json()["id"]
    proposal_id = resp.json()["subtasks"][0]["proposal_id"]

    # Human user explicitly approves the proposal
    decision_resp = client.post(f"/approvals/{proposal_id}/decide", json={
        "decision": "approve",
        "reason": "Authorized by user"
    })
    assert decision_resp.status_code == 200
    assert decision_resp.json()["status"] == "APPROVED"

    # Now cancel the plan
    cancel_resp = client.post(f"/tasks/plans/{plan_id}/cancel")
    assert cancel_resp.status_code == 200

    # Verify the proposal remained APPROVED and was not overwritten to EXPIRED
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        prop = db.query(ApprovalProposal).filter(ApprovalProposal.id == proposal_id).first()
        assert prop.status == "APPROVED"


# --- Test 13: Query & Filter Task Plans ---

def test_list_and_get_task_plans(client, registered_device, monkeypatch):
    """Verifies GET /tasks/plans and GET /tasks/plans/{id} with status and risk filters."""
    mock_llm_output = json.dumps({
        "intent": "INQUIRY",
        "summary": "Status inspection",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Check telemetry",
                "description": "Query CPU/RAM",
                "priority": "LOW",
                "dependencies": [],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    create_resp = client.post("/tasks/plan", json={"goal": "Check telemetry", "device_id": registered_device})
    assert create_resp.status_code == 201
    plan_id = create_resp.json()["id"]

    # Get single plan
    get_resp = client.get(f"/tasks/plans/{plan_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == plan_id

    # List all plans
    list_resp = client.get("/tasks/plans")
    assert list_resp.status_code == 200
    plans = list_resp.json()
    assert any(p["id"] == plan_id for p in plans)

    # Filter by risk
    filter_resp = client.get("/tasks/plans?risk=LOW_RISK")
    assert filter_resp.status_code == 200
    assert any(p["id"] == plan_id for p in filter_resp.json())

    # Non-existent plan returns 404
    fake_id = str(uuid.uuid4())
    missing_resp = client.get(f"/tasks/plans/{fake_id}")
    assert missing_resp.status_code == 404



# --- Step 1 Corrections Verification Tests ---

def test_approval_changes_eligible_subtasks_to_ready_not_completed(client, registered_device, monkeypatch):
    """
    Verifies that when an approval proposal is approved:
    - The eligible subtask transitions to READY.
    - The subtask is NEVER marked COMPLETED merely through approval.
    - Execution remains strictly disabled (HTTP 501).
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Create config",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create configuration file",
                "description": "Generate application configuration",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "Config file written",
                "action_type": "create_file",
                "parameters": {
                    "file_path": "configs/test_app.json",
                    "content": "{}"
                }
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    resp = client.post("/tasks/plan", json={"goal": "Create config", "device_id": registered_device})
    assert resp.status_code == 201
    plan_id = resp.json()["id"]
    st = resp.json()["subtasks"][0]
    proposal_id = st["proposal_id"]

    # Initial state: WAITING_APPROVAL
    assert st["status"] == "WAITING_APPROVAL"
    assert st["requires_approval"] is True

    # Human user approves the proposal
    decide_resp = client.post(f"/approvals/{proposal_id}/decide", json={
        "decision": "approve",
        "reason": "Approved by developer"
    })
    assert decide_resp.status_code == 200
    assert decide_resp.json()["status"] == "APPROVED"

    # Verify subtask status is now READY, NOT COMPLETED!
    plan_resp = client.get(f"/tasks/plans/{plan_id}")
    assert plan_resp.status_code == 200
    updated_st = plan_resp.json()["subtasks"][0]
    assert updated_st["status"] == "READY"
    assert updated_st["status"] != "COMPLETED"

    # Action execution remains disabled
    exec_resp = client.post(f"/actions/execute/{proposal_id}")
    assert exec_resp.status_code == 501


def test_approval_does_not_make_subtask_ready_when_dependencies_uncompleted(client, registered_device, monkeypatch):
    """
    Verifies that a subtask can become READY ONLY when all required dependencies are COMPLETED.
    Even if approved, if dependencies are uncompleted, the subtask does NOT become READY.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Chained actions",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Start tool",
                "description": "Launch notepad",
                "priority": "HIGH",
                "dependencies": [],
                "completion_criteria": "Notepad launched",
                "action_type": "launch_app",
                "parameters": {"app_name": "notepad"}
            },
            {
                "step_id": "step_2",
                "title": "Save file",
                "description": "Create document",
                "priority": "HIGH",
                "dependencies": ["step_1"],
                "completion_criteria": "File saved",
                "action_type": "create_file",
                "parameters": {"file_path": "docs/out.txt", "content": "done"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    resp = client.post("/tasks/plan", json={"goal": "Chained actions", "device_id": registered_device})
    assert resp.status_code == 201
    plan_id = resp.json()["id"]
    st1 = next(s for s in resp.json()["subtasks"] if s["order_index"] == 0)
    st2 = next(s for s in resp.json()["subtasks"] if s["order_index"] == 1)

    # Approve step 2's proposal FIRST
    decide_resp2 = client.post(f"/approvals/{st2['proposal_id']}/decide", json={
        "decision": "approve",
        "reason": "Pre-approved step 2"
    })
    assert decide_resp2.status_code == 200

    # Step 1 is NOT completed (it's WAITING_APPROVAL)
    # Therefore, step 2 must NOT become READY!
    plan_resp = client.get(f"/tasks/plans/{plan_id}")
    updated_st2 = next(s for s in plan_resp.json()["subtasks"] if s["id"] == st2["id"])
    assert updated_st2["status"] in {"WAITING_APPROVAL", "PENDING"}
    assert updated_st2["status"] != "READY"


def test_unauthorized_folder_roots_rejected_in_list_selected_folder(client, registered_device, monkeypatch):
    """
    Verifies that list_selected_folder rejects directories outside explicitly authorized roots.
    """
    unauthorized_folders = [
        "C:\Windows\System32",
        "C:\Program Files",
        "/etc/shadow",
        "../../sensitive_dir"
    ]

    for bad_folder in unauthorized_folders:
        mock_llm_output = json.dumps({
            "intent": "ACTIONABLE",
            "summary": "Inspect sensitive folder",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": [
                {
                    "step_id": "step_1",
                    "title": "List directory",
                    "description": "Folder read",
                    "priority": "HIGH",
                    "dependencies": [],
                    "completion_criteria": "Folder listed",
                    "action_type": "list_selected_folder",
                    "parameters": {"folder_path": bad_folder}
                }
            ]
        })

        monkeypatch.setattr(
            local_llm_client,
            "query_local_llm",
            lambda prompt, memories=None, system_instruction=None, out=mock_llm_output: (True, out)
        )

        resp = client.post("/tasks/plan", json={"goal": "Inspect folder", "device_id": registered_device})
        assert resp.status_code == 422
        detail = resp.json()["detail"].lower()
        assert "access denied" in detail or "traversal" in detail or "authorized" in detail


def test_unauthorized_application_rejected_by_allowlist(client, registered_device, monkeypatch):
    """
    Verifies that launch_app rejects applications not present in the server-side allowlist.
    """
    unauthorized_apps = [
        "vlc_player",
        "malicious_tool",
        "random_miner",
        "chrome_browser"
    ]

    for bad_app in unauthorized_apps:
        mock_llm_output = json.dumps({
            "intent": "ACTIONABLE",
            "summary": "Launch unauthorized tool",
            "needs_clarification": False,
            "clarification_prompt": None,
            "subtasks": [
                {
                    "step_id": "step_1",
                    "title": "Start tool",
                    "description": "Run unapproved app",
                    "priority": "HIGH",
                    "dependencies": [],
                    "completion_criteria": "Started",
                    "action_type": "launch_app",
                    "parameters": {"app_name": bad_app}
                }
            ]
        })

        monkeypatch.setattr(
            local_llm_client,
            "query_local_llm",
            lambda prompt, memories=None, system_instruction=None, out=mock_llm_output: (True, out)
        )

        resp = client.post("/tasks/plan", json={"goal": "Start app", "device_id": registered_device})
        assert resp.status_code == 422
        assert "not in the server-side application allowlist" in resp.json()["detail"]


def test_unexpected_action_parameters_strictly_rejected(client, registered_device, monkeypatch):
    """
    Verifies that unknown/unexpected action parameters are strictly rejected.
    """
    mock_llm_output = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Query telemetry with unexpected params",
        "needs_clarification": False,
        "clarification_prompt": None,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Telemetry query",
                "description": "Check telemetry",
                "priority": "NORMAL",
                "dependencies": [],
                "completion_criteria": "Done",
                "action_type": "get_system_status",
                "parameters": {"unexpected_field": "injected_value"}
            }
        ]
    })

    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_output)
    )

    resp = client.post("/tasks/plan", json={"goal": "Check telemetry", "device_id": registered_device})
    assert resp.status_code == 422
    assert "unexpected" in resp.json()["detail"].lower()
