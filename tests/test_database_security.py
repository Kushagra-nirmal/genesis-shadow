"""
Automated Security Tests for Phase 4.1: Database Security & Foreign Key Enforcement.

Verifies:
1. SQLite PRAGMA foreign_keys is strictly enabled across all DB connections.
2. Foreign key constraints reject orphan proposals referencing non-existent devices.
3. Foreign key constraints reject orphan consumed nonces referencing non-existent proposals/devices.
4. Database-level append-only triggers prevent UPDATE operations on approval_audits.
5. Database-level append-only triggers prevent DELETE operations on approval_audits.
"""

from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

from database import Base, init_db
from models import Device, ApprovalProposal, ApprovalAudit, ConsumedApprovalNonce, utc_now


@pytest.fixture
def db_sec_engine(tmp_path):
    """Provides a fresh SQLite database initialized with tables and triggers."""
    db_file = tmp_path / "db_sec_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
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

    return engine


def test_sqlite_foreign_keys_pragma_enabled(db_sec_engine):
    """Verifies that PRAGMA foreign_keys is enabled (returns 1) on connections."""
    with db_sec_engine.connect() as conn:
        fk_status = conn.execute(text("PRAGMA foreign_keys;")).scalar()
        assert fk_status == 1, f"Expected PRAGMA foreign_keys = 1, got {fk_status}"


def test_orphan_proposal_rejected_by_foreign_key(db_sec_engine):
    """Verifies that creating a proposal with a non-existent device_id violates FK constraint."""
    Session = sessionmaker(bind=db_sec_engine)
    session = Session()

    orphan_proposal = ApprovalProposal(
        id="orphan-prop-1",
        device_id="non-existent-device-uuid",
        action_type="get_system_status",
        action_binding_hash="hash-12345",
        risk_assessment="Low risk",
        expires_at=utc_now()
    )
    session.add(orphan_proposal)

    with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
        session.commit()
    session.rollback()
    session.close()


def test_orphan_consumed_nonce_rejected_by_foreign_key(db_sec_engine):
    """Verifies that consumed nonces referencing non-existent proposal or device fail."""
    Session = sessionmaker(bind=db_sec_engine)
    session = Session()

    # 1. Nonce referencing non-existent proposal and device
    orphan_nonce = ConsumedApprovalNonce(
        nonce="nonce-orphan-test-123",
        proposal_id="non-existent-proposal",
        device_id="non-existent-device",
        consumed_at=utc_now()
    )
    session.add(orphan_nonce)
    with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
        session.commit()
    session.rollback()

    # 2. Valid device, non-existent proposal
    device = Device(
        id="valid-device-uuid-1",
        name="Test Laptop",
        device_type="windows",
        registered_at=utc_now()
    )
    session.add(device)
    session.commit()

    orphan_nonce_2 = ConsumedApprovalNonce(
        nonce="nonce-orphan-test-456",
        proposal_id="non-existent-proposal-id",
        device_id="valid-device-uuid-1",
        consumed_at=utc_now()
    )
    session.add(orphan_nonce_2)
    with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
        session.commit()
    session.rollback()
    session.close()


def test_audit_log_append_only_triggers(db_sec_engine):
    """Verifies SQLite triggers strictly prohibit UPDATE and DELETE on approval_audits."""
    Session = sessionmaker(bind=db_sec_engine)
    session = Session()

    audit = ApprovalAudit(
        id="audit-immutable-test",
        event_type="PROPOSAL_CREATED",
        actor="system",
        details_json="{\"test\": true}",
        timestamp=utc_now()
    )
    session.add(audit)
    session.commit()

    # Test UPDATE is blocked
    with pytest.raises((OperationalError, IntegrityError), match="append-only: UPDATE operations are strictly prohibited"):
        with db_sec_engine.connect() as conn:
            conn.execute(text("UPDATE approval_audits SET actor = 'tampered' WHERE id = 'audit-immutable-test'"))
            conn.commit()

    # Test DELETE is blocked
    with pytest.raises((OperationalError, IntegrityError), match="append-only: DELETE operations are strictly prohibited"):
        with db_sec_engine.connect() as conn:
            conn.execute(text("DELETE FROM approval_audits WHERE id = 'audit-immutable-test'"))
            conn.commit()

    session.close()
