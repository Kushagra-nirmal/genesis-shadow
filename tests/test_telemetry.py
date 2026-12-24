"""
Integration tests for Genesis Shadow — Windows Telemetry Agent and AI Diagnostic Engine.
"""

from datetime import datetime, timezone
from pathlib import Path
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Add backend and windows-agent directory to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
AGENT_DIR = BASE_DIR / "windows-agent"

for p in (BACKEND_DIR, AGENT_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from database import Base, get_db
from main import app
from models import Device, TelemetrySnapshot, ApprovalAudit
from telemetry_collector import collect_system_snapshot


@pytest.fixture
def test_db(tmp_path):
    """Provides an isolated database for telemetry tests."""
    db_file = tmp_path / "test_telemetry.db"
    test_db_url = f"sqlite:///{db_file}"
    engine = create_engine(test_db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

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


@pytest.mark.skipif(sys.platform != "win32", reason="Uses native Win32 telemetry collector (ctypes.windll); Windows only")
def test_native_windows_telemetry_collector_diagnostics():
    """Verifies that the native user-space Windows collector produces valid, bounded diagnostic data."""
    snap = collect_system_snapshot(device_id="win-test-dev")

    assert snap["device_id"] == "win-test-dev"
    assert "system" in snap
    assert snap["system"]["os_name"] == "Windows"
    assert snap["system"]["uptime_hours"] >= 0.0

    assert "cpu" in snap
    assert 0.0 <= snap["cpu"]["percent_usage"] <= 100.0
    assert snap["cpu"]["logical_cores"] >= 1

    assert "memory" in snap
    assert snap["memory"]["total_gb"] > 0.0
    assert 0.0 <= snap["memory"]["percent_used"] <= 100.0

    assert "disk" in snap
    assert snap["disk"]["total_gb"] > 0.0
    assert snap["disk"]["free_gb"] >= 0.0

    # Battery may be None or structured
    if snap.get("battery"):
        bat = snap["battery"]
        if bat.get("percent") is not None:
            assert 0 <= bat["percent"] <= 100


@pytest.mark.skipif(sys.platform != "win32", reason="Uses native Win32 telemetry collector (ctypes.windll); Windows only")
def test_submit_telemetry_unregistered_device(test_db):
    """Submitting a snapshot for an unregistered device returns HTTP 404."""
    client = TestClient(app)
    dummy_id = str(uuid.uuid4())
    payload = collect_system_snapshot(device_id=dummy_id)

    res = client.post(f"/devices/{dummy_id}/telemetry", json=payload)
    assert res.status_code == 404
    assert "is not registered" in res.json()["detail"]


@pytest.mark.skipif(sys.platform != "win32", reason="Uses native Win32 telemetry collector (ctypes.windll); Windows only")
def test_submit_telemetry_mismatched_device_id(test_db):
    """Device ID in path differing from body returns HTTP 400."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    payload = collect_system_snapshot(device_id="different-device-id")
    res = client.post(f"/devices/{device_id}/telemetry", json=payload)
    assert res.status_code == 400
    assert "Mismatched device_id" in res.json()["detail"]


@pytest.mark.skipif(sys.platform != "win32", reason="Uses native Win32 telemetry collector (ctypes.windll); Windows only")
def test_submit_telemetry_extra_fields_rejected(test_db):
    """Schema rejects unexpected injected fields (extra='forbid')."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    payload = collect_system_snapshot(device_id=device_id)
    payload["injected_admin_override"] = True

    res = client.post(f"/devices/{device_id}/telemetry", json=payload)
    assert res.status_code == 400


@pytest.mark.skipif(sys.platform != "win32", reason="Uses native Win32 telemetry collector (ctypes.windll); Windows only")
def test_submit_and_retrieve_telemetry_and_audit(test_db):
    """Verifies end-to-end ingestion, retrieval, and audit ledger entry."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Kushagra ThinkPad", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    payload = collect_system_snapshot(device_id=device_id)
    post_res = client.post(f"/devices/{device_id}/telemetry", json=payload)
    assert post_res.status_code == 201
    snap_data = post_res.json()
    assert snap_data["device_id"] == device_id
    assert "id" in snap_data

    # Fetch latest
    get_res = client.get(f"/devices/{device_id}/telemetry/latest")
    assert get_res.status_code == 200
    latest = get_res.json()
    assert latest["id"] == snap_data["id"]

    # Verify audit log recorded event
    audit_res = client.get("/audit")
    assert audit_res.status_code == 200
    events = [a["event_type"] for a in audit_res.json()]
    assert "TELEMETRY_SNAPSHOT_RECORDED" in events


def test_ai_diagnostic_explanation_optimal(test_db):
    """Verifies AI explanation on a healthy, optimal device."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "My Windows Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    optimal_snapshot = {
        "device_id": device_id,
        "system": {
            "os_name": "Windows",
            "os_release": "11",
            "os_version": "10.0.26300",
            "hostname": "WORKSTATION",
            "uptime_hours": 12.5
        },
        "cpu": {
            "percent_usage": 15.0,
            "logical_cores": 16,
            "physical_cores": 8,
            "model": "Intel Core i7"
        },
        "memory": {
            "total_gb": 32.0,
            "available_gb": 22.0,
            "used_gb": 10.0,
            "percent_used": 31.2
        },
        "disk": {
            "drive": "C:",
            "total_gb": 1000.0,
            "free_gb": 750.0,
            "used_gb": 250.0,
            "percent_used": 25.0
        },
        "battery": {
            "percent": 90,
            "is_plugged_in": True,
            "status": "charging"
        }
    }

    client.post(f"/devices/{device_id}/telemetry", json=optimal_snapshot)

    exp_res = client.get(f"/devices/{device_id}/telemetry/explain")
    assert exp_res.status_code == 200
    data = exp_res.json()

    assert data["health_rating"] == "OPTIMAL"
    assert "peak operating condition" in data["summary"].lower()
    assert len(data["key_findings"]) >= 1
    assert "battery is currently charging" in data["battery_analysis"].lower()
    assert "ample headroom" in data["performance_analysis"].lower()


def test_ai_diagnostic_explanation_warning_and_critical(test_db):
    """Verifies AI explanation flags high pressure conditions (critical RAM, low battery, pegged CPU)."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "My Windows Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    strained_snapshot = {
        "device_id": device_id,
        "system": {
            "os_name": "Windows",
            "os_release": "11",
            "os_version": "10.0.26300",
            "hostname": "WORKSTATION",
            "uptime_hours": 200.0  # > 7 days
        },
        "cpu": {
            "percent_usage": 95.0,
            "logical_cores": 4,
            "physical_cores": 2,
            "model": "Intel Core i3"
        },
        "memory": {
            "total_gb": 8.0,
            "available_gb": 0.4,
            "used_gb": 7.6,
            "percent_used": 95.0
        },
        "disk": {
            "drive": "C:",
            "total_gb": 256.0,
            "free_gb": 10.0,
            "used_gb": 246.0,
            "percent_used": 96.0
        },
        "battery": {
            "percent": 8,
            "is_plugged_in": False,
            "status": "discharging"
        }
    }

    client.post(f"/devices/{device_id}/telemetry", json=strained_snapshot)

    exp_res = client.get(f"/devices/{device_id}/telemetry/explain")
    assert exp_res.status_code == 200
    data = exp_res.json()

    assert data["health_rating"] == "CRITICAL"
    assert "critical strain" in data["summary"].lower()
    # Check that recommendations mention battery and memory/disk
    recs_text = " ".join(data["recommendations"]).lower()
    assert "power" in recs_text or "battery" in recs_text
    assert "disk" in recs_text or "space" in recs_text or "ram" in recs_text or "processes" in recs_text


def test_explain_without_telemetry_raises_404(test_db):
    """Requesting explanation for a device without snapshots raises HTTP 404."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Empty Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    exp_res = client.get(f"/devices/{device_id}/telemetry/explain")
    assert exp_res.status_code == 404
    assert "No telemetry snapshots found" in exp_res.json()["detail"]
