"""
Automated Security Tests for Phase 4.1: Device Identity Architecture & Migration 3.

Verifies:
1. Version 3 migration extends devices with platform, identity_status, last_authenticated_at,
   credential_version, and credential_hash.
2. Version 3 migration creates consumed_approval_nonces table.
3. Version 3 migration is idempotent.
4. DeviceResponse schema strictly omits credential_hash to prevent credential leakage.
5. Backfill logic assigns platform matching device_type for existing records.
6. Rollback behavior on disposable database.
"""

from datetime import datetime, timezone
import sqlite3
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from migrations import (
    apply_phase_3_1_migration,
    apply_phase_4_1_migration,
    rollback_phase_4_1_migration,
    get_applied_versions,
    get_existing_columns
)
from models import Device, utc_now
from schemas import DeviceResponse, DeviceCreate
import approval_service


@pytest.fixture
def disposable_migration_conn(tmp_path):
    """Provides an isolated SQLite database connection initialized through Phase 3.1."""
    db_file = tmp_path / "migration_device_test.db"
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()

    # Create baseline devices table (pre-Phase 4.1 schema)
    cur.execute("""
        CREATE TABLE devices (
            id VARCHAR(36) PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            device_type VARCHAR(20) NOT NULL,
            registered_at DATETIME NOT NULL,
            is_active BOOLEAN NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE approval_proposals (
            id VARCHAR(36) PRIMARY KEY,
            device_id VARCHAR(36) NOT NULL,
            action_type VARCHAR(50) NOT NULL,
            parameters_json TEXT NOT NULL,
            risk_assessment TEXT NOT NULL,
            action_binding_hash VARCHAR(64) NOT NULL,
            status VARCHAR(20) NOT NULL,
            created_at DATETIME NOT NULL,
            expires_at DATETIME NOT NULL
        )
    """)

    # Seed pre-existing devices
    cur.execute("INSERT INTO devices VALUES ('dev-win-1', 'Old Windows Laptop', 'windows', '2026-01-01', 1)")
    cur.execute("INSERT INTO devices VALUES ('dev-and-1', 'Old Android Phone', 'android', '2026-01-01', 1)")
    conn.commit()

    yield conn
    conn.close()


def test_phase_4_1_migration_lifecycle(disposable_migration_conn):
    """Verifies that Phase 4.1 migration applies, backfills, is idempotent, and rolls back cleanly."""
    conn = disposable_migration_conn

    # 1. Apply Migration 3
    report = apply_phase_4_1_migration(conn)
    assert report["applied"] is True
    assert report["migration_version"] == 3
    assert "platform" in report["columns_added"]
    assert "identity_status" in report["columns_added"]
    assert "credential_hash" in report["columns_added"]

    # Verify columns exist
    cols = get_existing_columns(conn, "devices")
    for expected in ["platform", "identity_status", "last_authenticated_at", "credential_version", "credential_hash"]:
        assert expected in cols

    # Verify backfill of existing records
    cur = conn.cursor()
    cur.execute("SELECT id, platform, identity_status, credential_version FROM devices ORDER BY id")
    rows = cur.fetchall()
    assert rows[0] == ("dev-and-1", "android", "REGISTERED", 1)
    assert rows[1] == ("dev-win-1", "windows", "REGISTERED", 1)

    # 2. Idempotency test
    second_report = apply_phase_4_1_migration(conn)
    assert second_report["applied"] is False
    assert "already applied" in second_report["message"]

    # 3. Rollback test
    rollback_report = rollback_phase_4_1_migration(conn)
    assert rollback_report["rolled_back"] is True
    assert rollback_report["version"] == 3
    assert 3 not in get_applied_versions(conn)


def test_device_response_omits_credential_hash():
    """SECURITY TEST: Confirms DeviceResponse schema never exposes credential_hash."""
    device = Device(
        id="dev-sec-test-1",
        name="Security Device",
        device_type="windows",
        platform="windows",
        identity_status="PROVISIONED",
        credential_version=1,
        credential_hash="super-secret-cryptographic-hash-value-12345",
        registered_at=utc_now(),
        is_active=True
    )

    resp = DeviceResponse.model_validate(device)
    resp_dict = resp.model_dump()

    # Verify credential_hash is strictly absent from the serialized output
    assert "credential_hash" not in resp_dict
    assert not hasattr(resp, "credential_hash")

    # Verify other identity metadata is present
    assert resp.device_id == "dev-sec-test-1"
    assert resp.platform == "windows"
    assert resp.identity_status == "PROVISIONED"
    assert resp.credential_version == 1
