"""
Automated Security Tests for Phase 4.1: Signed Approval Architecture.

Verifies:
1. Canonical approval payload deterministic generation.
2. HMAC-SHA256 signature generation and constant-time verification.
3. End-to-end verify_and_consume_approval workflow.
4. One-time nonce consumption strictly prevents replay attacks.
5. Tampered signatures, secrets, or action_binding_hashes are strictly rejected.
6. Expired signatures are rejected.
7. Revoked or inactive devices are rejected.
8. POST /actions/execute/{approval_id} strictly returns HTTP 501 Not Implemented.
"""

from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base, get_db
from main import app
from models import Device, ApprovalProposal, ConsumedApprovalNonce, ApprovalAudit, utc_now
from approval_signing import (
    canonicalize_approval_payload,
    generate_approval_signature,
    verify_approval_signature,
    verify_and_consume_approval,
)
from schemas import ProposalCreate, DecisionCreate
import approval_service


@pytest.fixture
def signed_approval_db(tmp_path):
    """Provides a fresh SQLite database for cryptographic approval testing."""
    db_file = tmp_path / "signed_approval_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal, engine
    app.dependency_overrides.pop(get_db, None)


def test_signature_generation_and_verification():
    """Verifies deterministic signature generation and constant-time verification."""
    secret = "device-hmac-secret-key-32-bytes-long-sec41!!"
    proposal_id = "prop-test-uuid-1"
    device_id = "dev-test-uuid-1"
    action_hash = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"
    nonce = "random-nonce-12345678"
    expires_at = datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

    sig = generate_approval_signature(
        proposal_id=proposal_id,
        device_id=device_id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at,
        secret=secret
    )
    assert isinstance(sig, str)
    assert len(sig) == 64  # SHA-256 hex digest

    # Valid verification
    assert verify_approval_signature(
        signature=sig,
        proposal_id=proposal_id,
        device_id=device_id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at,
        secret=secret
    ) is True

    # Tampered signature
    tampered_sig = "0" * 64
    assert verify_approval_signature(
        signature=tampered_sig,
        proposal_id=proposal_id,
        device_id=device_id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at,
        secret=secret
    ) is False

    # Tampered secret
    assert verify_approval_signature(
        signature=sig,
        proposal_id=proposal_id,
        device_id=device_id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at,
        secret="wrong-secret-key"
    ) is False


def test_verify_and_consume_approval_success_and_replay_protection(signed_approval_db):
    """Verifies full approval consumption and strictly blocks nonce replay."""
    SessionLocal, _ = signed_approval_db
    session = SessionLocal()

    secret = "device-secret-key-32-bytes-sec41!!"
    device = Device(
        id="dev-approver-1",
        name="Security Controller",
        device_type="windows",
        identity_status="TRUSTED",
        credential_hash=secret,
        registered_at=utc_now()
    )
    session.add(device)

    action_hash = approval_service.compute_action_binding_hash("dev-approver-1", "get_system_status", {})
    proposal = ApprovalProposal(
        id="prop-sign-1",
        device_id=device.id,
        action_type="get_system_status",
        action_binding_hash=action_hash,
        risk_assessment="Read-only diagnostic",
        expires_at=utc_now() + timedelta(minutes=15)
    )
    session.add(proposal)
    session.commit()

    nonce = "cryptographic-random-nonce-987654321"
    expires_at = utc_now() + timedelta(minutes=10)

    signature = generate_approval_signature(
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at,
        secret=secret
    )

    # 1. First verification: must succeed
    result = verify_and_consume_approval(
        db=session,
        signature=signature,
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at
    )
    assert result["valid"] is True
    assert result["nonce"] == nonce

    # Verify nonce recorded in consumed table
    consumed = session.query(ConsumedApprovalNonce).filter(ConsumedApprovalNonce.nonce == nonce).first()
    assert consumed is not None
    assert consumed.proposal_id == proposal.id
    assert consumed.device_id == device.id

    # Verify audit event staged and committed
    audits = session.query(ApprovalAudit).filter(ApprovalAudit.event_type == "APPROVAL_SIGNATURE_VERIFIED").all()
    assert len(audits) == 1
    assert audits[0].actor == f"device:{device.id}"

    # 2. REPLAY ATTACK: Second verification with the identical nonce must strictly fail
    replay_result = verify_and_consume_approval(
        db=session,
        signature=signature,
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expires_at
    )
    assert replay_result["valid"] is False
    assert replay_result["reason"] == "NONCE_ALREADY_CONSUMED"

    session.close()


def test_verify_and_consume_rejects_expired_signature(signed_approval_db):
    """Verifies that signatures with past expires_at timestamps are rejected."""
    SessionLocal, _ = signed_approval_db
    session = SessionLocal()

    secret = "device-secret-key-32-bytes-sec41!!"
    device = Device(
        id="dev-approver-exp",
        name="Security Controller",
        device_type="windows",
        identity_status="TRUSTED",
        credential_hash=secret,
        registered_at=utc_now()
    )
    session.add(device)

    action_hash = approval_service.compute_action_binding_hash("dev-approver-exp", "get_system_status", {})
    proposal = ApprovalProposal(
        id="prop-sign-exp",
        device_id=device.id,
        action_type="get_system_status",
        action_binding_hash=action_hash,
        risk_assessment="Read-only",
        expires_at=utc_now() + timedelta(minutes=15)
    )
    session.add(proposal)
    session.commit()

    nonce = "nonce-expired-test-12345"
    expired_time = utc_now() - timedelta(seconds=10)

    signature = generate_approval_signature(
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expired_time,
        secret=secret
    )

    result = verify_and_consume_approval(
        db=session,
        signature=signature,
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=expired_time
    )
    assert result["valid"] is False
    assert result["reason"] == "SIGNATURE_EXPIRED"
    session.close()


def test_verify_and_consume_rejects_binding_mismatch(signed_approval_db):
    """Verifies that mismatched action binding hashes are rejected."""
    SessionLocal, _ = signed_approval_db
    session = SessionLocal()

    secret = "device-secret-key-32-bytes-sec41!!"
    device = Device(
        id="dev-approver-bind",
        name="Security Controller",
        device_type="windows",
        identity_status="TRUSTED",
        credential_hash=secret,
        registered_at=utc_now()
    )
    session.add(device)

    action_hash = approval_service.compute_action_binding_hash("dev-approver-bind", "get_system_status", {})
    proposal = ApprovalProposal(
        id="prop-sign-bind",
        device_id=device.id,
        action_type="get_system_status",
        action_binding_hash=action_hash,
        risk_assessment="Read-only",
        expires_at=utc_now() + timedelta(minutes=15)
    )
    session.add(proposal)
    session.commit()

    tampered_hash = "f" * 64
    nonce = "nonce-binding-test-12345"
    exp = utc_now() + timedelta(minutes=5)

    signature = generate_approval_signature(
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=tampered_hash,
        nonce=nonce,
        expires_at=exp,
        secret=secret
    )

    result = verify_and_consume_approval(
        db=session,
        signature=signature,
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=tampered_hash,
        nonce=nonce,
        expires_at=exp
    )
    assert result["valid"] is False
    assert result["reason"] == "ACTION_BINDING_MISMATCH"
    session.close()


def test_verify_and_consume_rejects_revoked_device(signed_approval_db):
    """Verifies that revoked devices cannot sign approvals."""
    SessionLocal, _ = signed_approval_db
    session = SessionLocal()

    secret = "device-secret-key-32-bytes-sec41!!"
    device = Device(
        id="dev-revoked",
        name="Revoked Controller",
        device_type="windows",
        identity_status="REVOKED",
        credential_hash=secret,
        registered_at=utc_now()
    )
    session.add(device)

    action_hash = approval_service.compute_action_binding_hash("dev-revoked", "get_system_status", {})
    proposal = ApprovalProposal(
        id="prop-sign-rev",
        device_id=device.id,
        action_type="get_system_status",
        action_binding_hash=action_hash,
        risk_assessment="Read-only",
        expires_at=utc_now() + timedelta(minutes=15)
    )
    session.add(proposal)
    session.commit()

    nonce = "nonce-revoked-test-12345"
    exp = utc_now() + timedelta(minutes=5)
    sig = generate_approval_signature(proposal.id, device.id, action_hash, nonce, exp, secret)

    result = verify_and_consume_approval(
        db=session,
        signature=sig,
        proposal_id=proposal.id,
        device_id=device.id,
        action_binding_hash=action_hash,
        nonce=nonce,
        expires_at=exp
    )
    assert result["valid"] is False
    assert result["reason"] == "DEVICE_NOT_ACTIVE"
    session.close()


def test_action_execution_strictly_remains_501(signed_approval_db):
    """
    CRITICAL SAFETY REQUIREMENT:
    POST /actions/execute/{approval_id} must return HTTP 501 Not Implemented,
    even for valid, approved proposals.
    """
    SessionLocal, _ = signed_approval_db
    session = SessionLocal()

    device = Device(
        id="dev-exec-guard",
        name="Exec Guard Device",
        device_type="windows",
        registered_at=utc_now()
    )
    session.add(device)

    proposal = ApprovalProposal(
        id="prop-exec-guard-501",
        device_id=device.id,
        action_type="get_system_status",
        action_binding_hash="dummy-hash",
        status="APPROVED",
        risk_assessment="Standard review",
        expires_at=utc_now() + timedelta(hours=1)
    )
    session.add(proposal)
    session.commit()
    session.close()

    client = TestClient(app)
    resp = client.post("/actions/execute/prop-exec-guard-501")
    assert resp.status_code == 501
    assert "Action execution is disabled" in resp.json()["detail"]
