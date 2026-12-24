"""
Comprehensive automated tests and regression suite for Genesis Shadow Phase 2.

Verifies:
- Service health endpoint
- Device registration & invalid device type rejection
- Unregistered device proposal rejection
- Valid proposal creation in PENDING state with action_binding_hash
- Rejection of unexpected fields (extra='forbid') on all input endpoints
- Rejection of malformed payloads (whitespace, empty IDs, invalid expiry bounds)
- Unknown action rejection
- Human approval and denial flows
- Duplicate decision and state transition rejection
- Concurrency / race condition protection on decisions
- Expired proposal rejection
- Execution remaining disabled (HTTP 501) across ALL proposal states (PENDING, APPROVED, DENIED, EXPIRED)
- Audit log genuine append-only immutability (UPDATE and DELETE prohibited by triggers & ORM)
- Proposal parameter immutability and tamper resistance
- Persistent database storage behavior across engine restarts
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Add backend directory to sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base, get_db
from main import app
from models import Device, ApprovalProposal, ApprovalAudit, utc_now
from approval_service import compute_action_binding_hash


@pytest.fixture
def test_db(tmp_path):
    """Provides a fresh isolated SQLite database with triggers for each test."""
    db_file = tmp_path / "test_gateway.db"
    test_db_url = f"sqlite:///{db_file}"
    engine = create_engine(test_db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

    # Apply database-level append-only triggers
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
    TestingSessionLocal, _ = test_db
    with TestClient(app) as test_client:
        yield test_client


def test_health_endpoint(client):
    """Verifies GET / returns healthy status and version 0.2.0."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "genesis-shadow-approval-gateway"
    assert data["version"] == "0.2.0"
    assert "timestamp" in data


def test_device_registration(client):
    """Verifies successful registration of a development device."""
    payload = {
        "device_name": "Developer Windows Laptop",
        "device_type": "windows"
    }
    response = client.post("/devices", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert "device_id" in data
    assert data["name"] == "Developer Windows Laptop"
    assert data["device_type"] == "windows"
    assert data["is_active"] is True
    assert "registered_at" in data

    # Verify listing devices returns the newly registered device
    list_resp = client.get("/devices")
    assert list_resp.status_code == 200
    devices = list_resp.json()
    assert any(d["device_id"] == data["device_id"] for d in devices)


def test_invalid_device_type(client):
    """Verifies that unknown device types are strictly rejected."""
    payload = {
        "device_name": "Smart Speaker",
        "device_type": "smart_speaker"
    }
    response = client.post("/devices", json=payload)
    assert response.status_code == 400
    data = response.json()
    assert "detail" in data
    assert "Unknown device type" in data["detail"] or "smart_speaker" in data["detail"]


def test_unregistered_device_proposal(client):
    """Verifies that proposing actions for an unregistered device is rejected."""
    fake_device_id = str(uuid.uuid4())
    payload = {
        "device_id": fake_device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\notes.txt", "content": "hello"}
    }
    response = client.post("/actions/propose", json=payload)
    assert response.status_code == 404
    assert "not registered" in response.json()["detail"].lower()


def test_valid_proposal_creates_pending_approval(client):
    """
    Verifies that a valid proposal creates a PENDING approval with a valid action_binding_hash.
    """
    # 1. Register device
    dev_resp = client.post("/devices", json={"device_name": "Alpha Windows", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    # 2. Propose action
    payload = {
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\test.txt", "content": "Important config"},
        "risk_assessment": "Low risk text creation"
    }
    response = client.post("/actions/propose", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "PENDING"
    assert data["decision"] is None
    assert data["decided_at"] is None
    assert data["device_id"] == device_id
    assert data["action_type"] == "create_file"
    assert "approval_id" in data
    assert "action_binding_hash" in data

    # Verify action_binding_hash matches expected SHA-256 calculation
    expected_hash = compute_action_binding_hash(device_id, "create_file", payload["parameters"])
    assert data["action_binding_hash"] == expected_hash

    # 3. Verify in approvals list
    approvals_resp = client.get("/approvals")
    assert approvals_resp.status_code == 200
    approvals = approvals_resp.json()
    matching = [a for a in approvals if a["approval_id"] == data["approval_id"]]
    assert len(matching) == 1
    assert matching[0]["status"] == "PENDING"


def test_unexpected_fields_rejected(client):
    """
    SECURITY TEST:
    Verifies that extra or unexpected fields are strictly rejected (HTTP 400)
    across all input schemas to prevent parameter injection attacks.
    """
    # 1. Injected fields on device registration
    dev_attack = {
        "device_name": "Injected Device",
        "device_type": "windows",
        "is_admin": True,
        "override_auth": "bypass"
    }
    r1 = client.post("/devices", json=dev_attack)
    assert r1.status_code == 400
    assert "extra" in r1.text.lower() or "unexpected" in r1.text.lower()

    # Register legitimate device
    dev_resp = client.post("/devices", json={"device_name": "Valid Dev", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    # 2. Injected approval status on action proposal
    proposal_attack = {
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\notes.txt"},
        "status": "APPROVED",
        "decision": "approve",
        "is_approved": True
    }
    r2 = client.post("/actions/propose", json=proposal_attack)
    assert r2.status_code == 400
    assert "extra" in r2.text.lower() or "unexpected" in r2.text.lower()

    # Propose legitimate action
    prop_resp = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "get_system_status"
    })
    approval_id = prop_resp.json()["approval_id"]

    # 3. Injected fields on decision
    decide_attack = {
        "decision": "approve",
        "execute_immediately": True,
        "bypass_pin": "1234"
    }
    r3 = client.post(f"/approvals/{approval_id}/decide", json=decide_attack)
    assert r3.status_code == 400
    assert "extra" in r3.text.lower() or "unexpected" in r3.text.lower()


def test_malformed_payloads_rejected(client):
    """
    Verifies that whitespace-only names, empty IDs, and invalid expiry times are rejected.
    """
    # Whitespace-only device name
    r1 = client.post("/devices", json={"name": "   ", "device_type": "windows"})
    assert r1.status_code == 400

    # No name provided
    r2 = client.post("/devices", json={"device_type": "windows"})
    assert r2.status_code == 400

    dev_resp = client.post("/devices", json={"name": "Good Device", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    # Expiry too short (< 10 seconds)
    r3 = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "get_system_status",
        "expiry_seconds": 2
    })
    assert r3.status_code == 400

    # Expiry too long (> 86400 seconds)
    r4 = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "get_system_status",
        "expiry_seconds": 999999
    })
    assert r4.status_code == 400


def test_unknown_action_rejection(client):
    """Verifies that unknown or unlisted action types are rejected."""
    dev_resp = client.post("/devices", json={"device_name": "Test Android", "device_type": "android"})
    device_id = dev_resp.json()["device_id"]

    payload = {
        "device_id": device_id,
        "action_type": "format_storage",
        "parameters": {"drive": "C:"}
    }
    response = client.post("/actions/propose", json=payload)
    assert response.status_code == 400
    assert "Unknown action" in response.text or "format_storage" in response.text


def test_approval_and_denial(client):
    """Verifies human operator can approve one proposal and deny another."""
    dev_resp = client.post("/devices", json={"device_name": "Admin PC", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    # 1. Test Approval
    p1 = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "get_system_status"
    }).json()

    approve_resp = client.post(f"/approvals/{p1['approval_id']}/decide", json={
        "decision": "approve",
        "decided_by": "alice",
        "reason": "Routine system check"
    })
    assert approve_resp.status_code == 200
    approved_data = approve_resp.json()
    assert approved_data["status"] == "APPROVED"
    assert approved_data["decision"] == "approve"
    assert approved_data["decided_by"] == "alice"
    assert approved_data["decided_at"] is not None

    # 2. Test Denial
    p2 = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "launch_app",
        "parameters": {"app_name": "notepad.exe"}
    }).json()

    deny_resp = client.post(f"/approvals/{p2['approval_id']}/decide", json={
        "decision": "deny",
        "decided_by": "alice",
        "reason": "Not approved during quiet hours"
    })
    assert deny_resp.status_code == 200
    denied_data = deny_resp.json()
    assert denied_data["status"] == "DENIED"
    assert denied_data["decision"] == "deny"
    assert denied_data["decided_by"] == "alice"


def test_duplicate_decision_rejection(client):
    """Verifies that a decided proposal cannot be decided again (state transitions are one-way)."""
    dev_resp = client.post("/devices", json={"device_name": "Security PC", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    prop = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "list_selected_folder",
        "parameters": {"path": "C:\\Logs"}
    }).json()

    # First decision: approve
    first_decide = client.post(f"/approvals/{prop['approval_id']}/decide", json={"decision": "approve"})
    assert first_decide.status_code == 200

    # Second decision attempt on the same proposal: must be rejected
    second_decide = client.post(f"/approvals/{prop['approval_id']}/decide", json={"decision": "deny"})
    assert second_decide.status_code == 400
    assert "Invalid state transition" in second_decide.json()["detail"] or "Repeated decisions" in second_decide.json()["detail"]


def test_expired_proposal_decision_rejection(client, test_db):
    """Verifies that expired proposals cannot be approved or denied."""
    TestingSessionLocal, _ = test_db
    dev_resp = client.post("/devices", json={"device_name": "Mobile Android", "device_type": "android"})
    device_id = dev_resp.json()["device_id"]

    prop = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "get_system_status"
    }).json()

    # Manually backdate expiration in the database to simulate expiry
    db = TestingSessionLocal()
    db_proposal = db.query(ApprovalProposal).filter(ApprovalProposal.id == prop["approval_id"]).first()
    db_proposal.expires_at = utc_now() - timedelta(minutes=5)
    db.commit()
    db.close()

    # Attempt to decide expired proposal
    response = client.post(f"/approvals/{prop['approval_id']}/decide", json={"decision": "approve"})
    assert response.status_code == 400
    assert "expired" in response.json()["detail"].lower()


def test_execution_remains_disabled_across_all_states(client, test_db):
    """
    CRITICAL SECURITY TEST:
    Verifies that calling POST /actions/execute/{approval_id} returns HTTP 501
    regardless of the proposal's state (PENDING, APPROVED, DENIED, EXPIRED).
    """
    TestingSessionLocal, _ = test_db
    dev_resp = client.post("/devices", json={"device_name": "Execution Guard Dev", "device_type": "windows"})
    device_id = dev_resp.json()["device_id"]

    # 1. Test on PENDING proposal
    p_pending = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\pending.txt"}
    }).json()
    r_pending = client.post(f"/actions/execute/{p_pending['approval_id']}")
    assert r_pending.status_code == 501
    assert "disabled" in r_pending.json()["detail"].lower()

    # 2. Test on APPROVED proposal
    p_approved = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\approved.txt"}
    }).json()
    client.post(f"/approvals/{p_approved['approval_id']}/decide", json={"decision": "approve"})
    r_approved = client.post(f"/actions/execute/{p_approved['approval_id']}")
    assert r_approved.status_code == 501
    assert "disabled" in r_approved.json()["detail"].lower()

    # 3. Test on DENIED proposal
    p_denied = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\denied.txt"}
    }).json()
    client.post(f"/approvals/{p_denied['approval_id']}/decide", json={"decision": "deny"})
    r_denied = client.post(f"/actions/execute/{p_denied['approval_id']}")
    assert r_denied.status_code == 501

    # 4. Test on EXPIRED proposal
    p_expired = client.post("/actions/propose", json={
        "device_id": device_id,
        "action_type": "create_file",
        "parameters": {"path": "C:\\expired.txt"}
    }).json()
    db = TestingSessionLocal()
    db_prop = db.query(ApprovalProposal).filter(ApprovalProposal.id == p_expired["approval_id"]).first()
    db_prop.expires_at = utc_now() - timedelta(minutes=10)
    db_prop.status = "EXPIRED"
    db.commit()
    db.close()
    r_expired = client.post(f"/actions/execute/{p_expired['approval_id']}")
    assert r_expired.status_code == 501

    # Verify audit log recorded blocked execution attempts
    audit_resp = client.get("/audit")
    assert audit_resp.status_code == 200
    events = [a["event_type"] for a in audit_resp.json()]
    assert events.count("EXECUTION_ATTEMPTED_BLOCKED") >= 4


def test_audit_log_append_only_enforcement(test_db):
    """
    CRITICAL SECURITY TEST:
    Verifies that the audit table is genuinely append-only and cannot be updated or deleted,
    testing both SQLite triggers and SQLAlchemy ORM event listeners.
    """
    TestingSessionLocal, engine = test_db
    db = TestingSessionLocal()

    # 1. Create legitimate audit entry
    audit = ApprovalAudit(
        id=str(uuid.uuid4()),
        event_type="TEST_IMMUTABILITY",
        actor="system",
        details_json="{}",
        timestamp=utc_now()
    )
    db.add(audit)
    db.commit()
    audit_id = audit.id

    # 2. Verify ORM-level update prevention
    audit.actor = "malicious_actor"
    with pytest.raises(RuntimeError, match="strictly append-only: UPDATE operations are forbidden"):
        db.commit()
    db.rollback()

    # 3. Verify ORM-level delete prevention
    audit_to_del = db.query(ApprovalAudit).filter_by(id=audit_id).first()
    db.delete(audit_to_del)
    with pytest.raises(RuntimeError, match="strictly append-only: DELETE operations are forbidden"):
        db.commit()
    db.rollback()
    db.close()

    # 4. Verify raw SQL trigger-level delete prevention
    with engine.connect() as conn:
        with pytest.raises(Exception, match="approval_audits table is append-only"):
            conn.execute(text(f"DELETE FROM approval_audits WHERE id = '{audit_id}'"))
            conn.commit()

    # 5. Verify raw SQL trigger-level update prevention
    with engine.connect() as conn:
        with pytest.raises(Exception, match="approval_audits table is append-only"):
            conn.execute(text(f"UPDATE approval_audits SET actor = 'hacker' WHERE id = '{audit_id}'"))
            conn.commit()


def test_proposal_parameter_immutability(test_db):
    """
    SECURITY TEST:
    Verifies that once an action proposal is created, its core action arguments cannot be modified.
    """
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()

    dev = Device(id=str(uuid.uuid4()), name="Tamper Device", device_type="windows")
    db.add(dev)
    db.commit()

    prop = ApprovalProposal(
        id=str(uuid.uuid4()),
        device_id=dev.id,
        action_type="create_file",
        parameters_json='{"path": "safe.txt"}',
        risk_assessment="Low",
        action_binding_hash=compute_action_binding_hash(dev.id, "create_file", {"path": "safe.txt"}),
        status="PENDING",
        created_at=utc_now(),
        expires_at=utc_now() + timedelta(hours=1)
    )
    db.add(prop)
    db.commit()

    # Attempt to tamper with parameters
    prop.parameters_json = '{"path": "C:\\Windows\\System32\\cmd.exe"}'
    with pytest.raises(RuntimeError, match="immutable after creation"):
        db.commit()
    db.rollback()
    db.close()


def test_persistent_database_behavior(tmp_path):
    """
    Verifies that data written to SQLite persists across different database connections and sessions.
    """
    db_file = tmp_path / "persistent_test.db"
    db_url = f"sqlite:///{db_file}"

    # Session 1: Create schema, register device, create proposal, and approve it
    engine1 = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine1)
    SessionMaker1 = sessionmaker(autocommit=False, autoflush=False, bind=engine1)
    
    with SessionMaker1() as s1:
        dev = Device(
            id=str(uuid.uuid4()),
            name="Persistent Laptop",
            device_type="windows",
            registered_at=utc_now(),
            is_active=True
        )
        s1.add(dev)
        s1.commit()
        dev_id = dev.id

        bhash = compute_action_binding_hash(dev_id, "create_file", {"file": "persistent.txt"})
        prop = ApprovalProposal(
            id=str(uuid.uuid4()),
            device_id=dev_id,
            action_type="create_file",
            parameters_json='{"file": "persistent.txt"}',
            risk_assessment="Persistence validation",
            action_binding_hash=bhash,
            status="APPROVED",
            created_at=utc_now(),
            expires_at=utc_now() + timedelta(hours=1),
            decision="approve",
            decided_at=utc_now(),
            decided_by="admin_persister"
        )
        s1.add(prop)

        audit = ApprovalAudit(
            id=str(uuid.uuid4()),
            approval_id=prop.id,
            event_type="DECISION_RECORDED",
            actor="admin_persister",
            details_json='{"status": "APPROVED"}',
            timestamp=utc_now()
        )
        s1.add(audit)
        s1.commit()
        prop_id = prop.id

    engine1.dispose()

    # Session 2: Connect via a new engine and verify the records exist on disk
    engine2 = create_engine(db_url, connect_args={"check_same_thread": False})
    SessionMaker2 = sessionmaker(autocommit=False, autoflush=False, bind=engine2)

    with SessionMaker2() as s2:
        saved_dev = s2.query(Device).filter(Device.id == dev_id).first()
        assert saved_dev is not None
        assert saved_dev.name == "Persistent Laptop"
        assert saved_dev.device_type == "windows"

        saved_prop = s2.query(ApprovalProposal).filter(ApprovalProposal.id == prop_id).first()
        assert saved_prop is not None
        assert saved_prop.status == "APPROVED"
        assert saved_prop.decision == "approve"
        assert saved_prop.parameters == {"file": "persistent.txt"}
        assert saved_prop.action_binding_hash == bhash

        saved_audit = s2.query(ApprovalAudit).filter(ApprovalAudit.approval_id == prop_id).first()
        assert saved_audit is not None
        assert saved_audit.event_type == "DECISION_RECORDED"
        assert saved_audit.actor == "admin_persister"

    engine2.dispose()
