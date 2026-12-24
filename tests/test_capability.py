"""
Integration and Unit Tests for Genesis Shadow — Phase 2B: Telemetry-Informed Planning.

Verifies:
- High RAM availability -> NORMAL
- Low RAM availability (moderate constraint -> LIGHTWEIGHT, critical exhaustion -> DEFERRED)
- High CPU load (CPU alone does not cause DEFERRED; severe CPU + memory contention -> DEFERRED)
- Low disk availability (moderate constraint -> LIGHTWEIGHT, critical exhaustion -> DEFERRED)
- Battery states (low battery on AC -> NORMAL; low discharging -> LIGHTWEIGHT; critical discharging -> DEFERRED)
- Stale telemetry (> 300s) -> INSUFFICIENT_DATA with is_stale=True
- Missing telemetry -> INSUFFICIENT_DATA
- Invalid telemetry (out-of-bounds metrics) -> INSUFFICIENT_DATA
- Inconsistent telemetry (available RAM > total RAM) -> INSUFFICIENT_DATA
- Deterministic evaluation repeatability
- Thermal measurements and battery wear are never claimed or invented
- GET /devices/{device_id}/capability API endpoint behavior
- Planning integration: capability assessment included in task plan response
"""

from datetime import datetime, timedelta, timezone
from typing import Optional
import json
from pathlib import Path
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Add backend and windows-agent to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
AGENT_DIR = BASE_DIR / "windows-agent"

for p in (BACKEND_DIR, AGENT_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from database import Base, get_db
from main import app
from models import Device, TelemetrySnapshot, ApprovalAudit, TaskPlan, SubTask, utc_now
from schemas import (
    CapabilityClassification,
    ResourceCapabilityAssessment,
    LLMPlanDraft,
    LLMSubTaskDraft
)
import capability_service
import task_service
import local_llm_client


@pytest.fixture
def test_db(tmp_path):
    """Provides an isolated database for capability tests with append-only audit triggers."""
    db_file = tmp_path / "test_capability.db"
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


def _make_snapshot_payload(
    device_id: str,
    cpu_percent: float = 15.0,
    logical_cores: int = 16,
    total_ram_gb: float = 32.0,
    available_ram_gb: float = 24.0,
    ram_percent_used: Optional[float] = None,
    disk_total_gb: float = 1000.0,
    disk_free_gb: float = 750.0,
    disk_percent_used: Optional[float] = None,
    battery_percent: Optional[int] = 90,
    is_plugged_in: Optional[bool] = True,
    battery_status: str = "charging"
):
    """Helper to build a valid TelemetrySnapshotCreate payload."""
    calc_ram_pct = round((total_ram_gb - available_ram_gb) / total_ram_gb * 100.0, 1) if ram_percent_used is None else ram_percent_used
    calc_disk_pct = round((disk_total_gb - disk_free_gb) / disk_total_gb * 100.0, 1) if disk_percent_used is None else disk_percent_used
    payload = {
        "device_id": device_id,
        "system": {
            "os_name": "Windows",
            "os_release": "11",
            "os_version": "10.0.26300",
            "hostname": "TEST-HOST",
            "uptime_hours": 24.0
        },
        "cpu": {
            "percent_usage": cpu_percent,
            "logical_cores": logical_cores,
            "physical_cores": 8,
            "model": "Intel Core i7"
        },
        "memory": {
            "total_gb": total_ram_gb,
            "available_gb": available_ram_gb,
            "used_gb": round(total_ram_gb - available_ram_gb, 2),
            "percent_used": calc_ram_pct
        },
        "disk": {
            "drive": "C:",
            "total_gb": disk_total_gb,
            "free_gb": disk_free_gb,
            "used_gb": round(disk_total_gb - disk_free_gb, 2),
            "percent_used": calc_disk_pct
        }
    }
    if battery_percent is not None:
        payload["battery"] = {
            "percent": battery_percent,
            "is_plugged_in": is_plugged_in,
            "status": battery_status
        }
    return payload


def test_high_ram_availability_yields_normal(test_db):
    """Verifies that high RAM and healthy resources result in NORMAL classification."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Optimal Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    snap = _make_snapshot_payload(
        device_id=device_id,
        cpu_percent=12.0,
        total_ram_gb=32.0,
        available_ram_gb=24.0,
        ram_percent_used=25.0,
        disk_free_gb=500.0,
        is_plugged_in=True
    )
    post_res = client.post(f"/devices/{device_id}/telemetry", json=snap)
    assert post_res.status_code == 201

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    data = cap_res.json()

    assert data["classification"] == "NORMAL"
    assert data["device_id"] == device_id
    assert data["available_ram_gb"] == 24.0
    assert data["total_ram_gb"] == 32.0
    assert data["is_stale"] is False
    assert len(data["reasons"]) > 0


def test_low_ram_availability_moderate_and_critical(test_db):
    """Verifies moderate RAM constraint -> LIGHTWEIGHT and critical RAM exhaustion -> DEFERRED."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Low RAM Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # 1. Moderate RAM constraint: available_ram_gb = 1.2 GB (< 2.0 GB threshold)
    snap_moderate = _make_snapshot_payload(
        device_id=device_id,
        total_ram_gb=8.0,
        available_ram_gb=1.2,
        ram_percent_used=85.0
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_moderate)

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    assert cap_res.json()["classification"] == "LIGHTWEIGHT"
    assert any("RAM" in r for r in cap_res.json()["reasons"])

    # 2. Critical RAM exhaustion: available_ram_gb = 0.3 GB (< 0.5 GB threshold)
    snap_critical = _make_snapshot_payload(
        device_id=device_id,
        total_ram_gb=8.0,
        available_ram_gb=0.3,
        ram_percent_used=96.2
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_critical)

    cap_res2 = client.get(f"/devices/{device_id}/capability")
    assert cap_res2.status_code == 200
    assert cap_res2.json()["classification"] == "DEFERRED"
    assert any("Critical RAM" in r for r in cap_res2.json()["reasons"])


def test_high_cpu_load_does_not_infer_hardware_capability_alone(test_db):
    """
    Verifies that high CPU utilization alone indicates active load (LIGHTWEIGHT),
    NOT insufficient hardware capability and NOT deferred execution unless combined with high memory.
    """
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Busy Workstation", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # High CPU (96%), but large physical RAM (32 GB with 22 GB free, 31% used), ample disk, AC power
    snap_busy_cpu = _make_snapshot_payload(
        device_id=device_id,
        cpu_percent=96.0,
        total_ram_gb=32.0,
        available_ram_gb=22.0,
        ram_percent_used=31.0,
        disk_free_gb=500.0,
        is_plugged_in=True
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_busy_cpu)

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    data = cap_res.json()

    # Must be LIGHTWEIGHT (staggered scheduling advice), NOT DEFERRED
    assert data["classification"] == "LIGHTWEIGHT"
    assert any("Physical capacity" in r or "Elevated processor load" in r for r in data["reasons"])

    # Now verify: High CPU (96%) combined with High Memory (89% used) -> DEFERRED
    snap_combined = _make_snapshot_payload(
        device_id=device_id,
        cpu_percent=96.0,
        total_ram_gb=32.0,
        available_ram_gb=3.5,
        ram_percent_used=89.0,
        disk_free_gb=500.0,
        is_plugged_in=True
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_combined)

    cap_res2 = client.get(f"/devices/{device_id}/capability")
    assert cap_res2.status_code == 200
    assert cap_res2.json()["classification"] == "DEFERRED"
    assert any("contention" in r.lower() for r in cap_res2.json()["reasons"])


def test_low_disk_availability_moderate_and_critical(test_db):
    """Verifies low disk free space triggers LIGHTWEIGHT (moderate) or DEFERRED (critical)."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Disk Constrained", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # 1. Moderate disk constraint: 3.0 GB free (< 5.0 GB threshold)
    snap_moderate = _make_snapshot_payload(
        device_id=device_id,
        disk_total_gb=256.0,
        disk_free_gb=3.0,
        disk_percent_used=98.8
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_moderate)

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    # Note: 98.8% disk used triggers critical disk exhaustion (>= 95%) -> DEFERRED
    assert cap_res.json()["classification"] == "DEFERRED"

    # Moderate: 4.4 GB free and 89% used (< 95%, free < 5.0 GB)
    snap_mod2 = _make_snapshot_payload(
        device_id=device_id,
        disk_total_gb=40.0,
        disk_free_gb=4.4,
        disk_percent_used=89.0
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_mod2)

    cap_res2 = client.get(f"/devices/{device_id}/capability")
    assert cap_res2.status_code == 200
    assert cap_res2.json()["classification"] == "LIGHTWEIGHT"
    assert any("disk" in r.lower() or "storage" in r.lower() for r in cap_res2.json()["reasons"])


def test_battery_charge_conditions(test_db):
    """Verifies battery states: AC power vs low discharging vs critical discharging."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Mobile Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # 1. Low battery (8%) but plugged into AC power -> NORMAL (powered by outlet)
    snap_ac = _make_snapshot_payload(
        device_id=device_id,
        battery_percent=8,
        is_plugged_in=True
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_ac)
    res_ac = client.get(f"/devices/{device_id}/capability")
    assert res_ac.json()["classification"] == "NORMAL"

    # 2. Moderate low battery (20%) discharging on DC -> LIGHTWEIGHT
    snap_dc_low = _make_snapshot_payload(
        device_id=device_id,
        battery_percent=20,
        is_plugged_in=False,
        battery_status="discharging"
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_dc_low)
    res_dc_low = client.get(f"/devices/{device_id}/capability")
    assert res_dc_low.json()["classification"] == "LIGHTWEIGHT"
    assert any("battery" in r.lower() for r in res_dc_low.json()["reasons"])

    # 3. Critical low battery (10%) discharging on DC -> DEFERRED
    snap_dc_critical = _make_snapshot_payload(
        device_id=device_id,
        battery_percent=10,
        is_plugged_in=False,
        battery_status="discharging"
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap_dc_critical)
    res_dc_crit = client.get(f"/devices/{device_id}/capability")
    assert res_dc_crit.json()["classification"] == "DEFERRED"
    assert any("Critical low battery" in r for r in res_dc_crit.json()["reasons"])


def test_stale_telemetry_yields_insufficient_data(test_db):
    """Verifies that telemetry older than MAX_TELEMETRY_AGE_SECONDS results in INSUFFICIENT_DATA."""
    TestingSessionLocal, _ = test_db
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Stale Machine", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # Submit a snapshot
    snap = _make_snapshot_payload(device_id=device_id)
    post_res = client.post(f"/devices/{device_id}/telemetry", json=snap)
    assert post_res.status_code == 201
    snap_id = post_res.json()["id"]

    # Artificially age the snapshot in the database to 600 seconds ago
    db = TestingSessionLocal()
    try:
        t_row = db.query(TelemetrySnapshot).filter(TelemetrySnapshot.id == snap_id).first()
        t_row.timestamp = utc_now() - timedelta(seconds=600)
        db.commit()
    finally:
        db.close()

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    data = cap_res.json()
    assert data["classification"] == "INSUFFICIENT_DATA"
    assert data["is_stale"] is True
    assert data["telemetry_freshness_seconds"] >= 590.0
    assert any("stale" in r.lower() for r in data["reasons"])


def test_missing_telemetry_yields_insufficient_data(test_db):
    """Verifies that a registered device with no telemetry snapshots returns INSUFFICIENT_DATA."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Fresh Device", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    data = cap_res.json()
    assert data["classification"] == "INSUFFICIENT_DATA"
    assert data["is_stale"] is False
    assert data["telemetry_freshness_seconds"] is None
    assert any("No telemetry snapshots" in r for r in data["reasons"])


def test_invalid_and_inconsistent_telemetry_yields_insufficient_data(test_db):
    """Verifies that invalid or physically inconsistent telemetry metrics yield INSUFFICIENT_DATA."""
    TestingSessionLocal, _ = test_db
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Glitchy Device", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # Directly insert an inconsistent snapshot (available RAM > total RAM)
    inconsistent_payload = _make_snapshot_payload(
        device_id=device_id,
        total_ram_gb=16.0,
        available_ram_gb=32.0  # Impossible: 32 GB available out of 16 GB physical
    )

    db = TestingSessionLocal()
    try:
        t = TelemetrySnapshot(
            id=str(uuid.uuid4()),
            device_id=device_id,
            snapshot_json=json.dumps(inconsistent_payload),
            cpu_percent=10.0,
            memory_percent=50.0,
            disk_percent=20.0,
            timestamp=utc_now()
        )
        db.add(t)
        db.commit()
    finally:
        db.close()

    cap_res = client.get(f"/devices/{device_id}/capability")
    assert cap_res.status_code == 200
    data = cap_res.json()
    assert data["classification"] == "INSUFFICIENT_DATA"
    assert any("inconsistent" in r.lower() for r in data["reasons"])


def test_deterministic_evaluation_repeatability(test_db):
    """Verifies that multiple repeated evaluations with identical telemetry produce identical results."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Deterministic Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    snap = _make_snapshot_payload(device_id=device_id, cpu_percent=22.0, available_ram_gb=16.0)
    client.post(f"/devices/{device_id}/telemetry", json=snap)

    results = [client.get(f"/devices/{device_id}/capability").json() for _ in range(5)]
    classifications = [r["classification"] for r in results]
    reasons = [r["reasons"] for r in results]

    assert len(set(classifications)) == 1
    assert classifications[0] == "NORMAL"
    assert all(r == reasons[0] for r in reasons)


def test_unregistered_device_returns_404(test_db):
    """Verifies that querying capability for an unregistered device returns HTTP 404."""
    client = TestClient(app)
    dummy_id = str(uuid.uuid4())
    res = client.get(f"/devices/{dummy_id}/capability")
    assert res.status_code == 404
    assert "not registered" in res.json()["detail"].lower()


def test_no_thermal_or_battery_wear_claimed(test_db):
    """Verifies that thermal sensors and battery wear are never claimed or invented."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Desktop PC", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    snap = _make_snapshot_payload(device_id=device_id, battery_percent=None)
    client.post(f"/devices/{device_id}/telemetry", json=snap)

    res = client.get(f"/devices/{device_id}/capability")
    data = res.json()
    assert "Unavailable" in data["thermal_measurements"]
    assert "Unavailable" in data["battery_health_wear"]


def test_task_plan_integration_normal_capability(test_db, monkeypatch):
    """Verifies that task planning includes capability assessment for target device."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Worker Node", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    snap = _make_snapshot_payload(device_id=device_id, available_ram_gb=20.0, is_plugged_in=True)
    client.post(f"/devices/{device_id}/telemetry", json=snap)

    # Mock Ollama plan draft
    mock_llm_json = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Create project files and inspect directory",
        "needs_clarification": False,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create config file",
                "description": "Create configuration file in workspace",
                "action_type": "create_file",
                "parameters": {"file_path": "config.json", "content": "{}"},
                "completion_criteria": "File created",
                "priority": "NORMAL"
            }
        ]
    })
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_json)
    )

    plan_res = client.post("/tasks/plan", json={"goal": "Setup workspace", "device_id": device_id})
    assert plan_res.status_code == 201
    plan_data = plan_res.json()

    assert plan_data["device_id"] == device_id
    assert "capability_assessment" in plan_data
    cap = plan_data["capability_assessment"]
    assert cap is not None
    assert cap["classification"] == "NORMAL"
    assert "optimal" in cap["workload_suitability"].lower() or "capable" in cap["workload_suitability"].lower()
    assert cap["workload_estimate"]["kind"] == "ESTIMATE"
    assert "not measured" in cap["workload_estimate"]["method"]


def test_task_plan_integration_deferred_capability(test_db, monkeypatch):
    """Verifies that task planning on a critically constrained device attaches DEFERRED capability advice."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Dying Laptop", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # Critical battery (9%) on DC
    snap = _make_snapshot_payload(
        device_id=device_id,
        battery_percent=9,
        is_plugged_in=False,
        battery_status="discharging"
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap)

    mock_llm_json = json.dumps({
        "intent": "ACTIONABLE",
        "summary": "Run resource-intensive multi-step action",
        "needs_clarification": False,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create report",
                "description": "Write report file",
                "action_type": "create_file",
                "parameters": {"file_path": "report.txt", "content": "Done"},
                "completion_criteria": "Report created",
                "priority": "HIGH"
            }
        ]
    })
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_json)
    )

    plan_res = client.post("/tasks/plan", json={"goal": "Generate report", "device_id": device_id})
    assert plan_res.status_code == 201
    plan_data = plan_res.json()

    assert plan_data["capability_assessment"] is not None
    cap = plan_data["capability_assessment"]
    assert cap["classification"] == "DEFERRED"
    assert "DEFERRED" in plan_data["summary"]
    assert any("battery" in r.lower() for r in cap["reasons"])


def test_task_plan_integration_lightweight_recommends_smaller_subtasks(test_db, monkeypatch):
    """Verifies that moderate constraints recommend decomposing tasks into smaller sequential subtasks."""
    client = TestClient(app)
    dev_res = client.post("/devices", json={"name": "Lightweight Machine", "device_type": "windows"})
    device_id = dev_res.json()["device_id"]

    # Moderate RAM constraint (1.4 GB available, 82% used)
    snap = _make_snapshot_payload(
        device_id=device_id,
        total_ram_gb=8.0,
        available_ram_gb=1.4,
        ram_percent_used=82.5
    )
    client.post(f"/devices/{device_id}/telemetry", json=snap)

    mock_llm_json = json.dumps({
        "intent": "COMPLEX_PLAN",
        "summary": "Multi-step complex setup",
        "needs_clarification": False,
        "subtasks": [
            {
                "step_id": "step_1",
                "title": "Create step 1",
                "description": "Create first file",
                "action_type": "create_file",
                "parameters": {"file_path": "step1.txt", "content": "1"},
                "completion_criteria": "Created 1",
                "priority": "NORMAL"
            },
            {
                "step_id": "step_2",
                "title": "Create step 2",
                "description": "Create second file",
                "action_type": "create_file",
                "parameters": {"file_path": "step2.txt", "content": "2"},
                "completion_criteria": "Created 2",
                "priority": "NORMAL"
            }
        ]
    })
    monkeypatch.setattr(
        local_llm_client,
        "query_local_llm",
        lambda prompt, memories=None, system_instruction=None: (True, mock_llm_json)
    )

    plan_res = client.post("/tasks/plan", json={"goal": "Multi-step setup", "device_id": device_id})
    assert plan_res.status_code == 201
    plan_data = plan_res.json()

    cap = plan_data["capability_assessment"]
    assert cap is not None
    assert cap["classification"] == "LIGHTWEIGHT"
    assert "LIGHTWEIGHT" in plan_data["summary"]
    assert any("smaller" in rec.lower() or "sequential" in rec.lower() for rec in cap["recommendations"])

    # Test GET /tasks/plans/{plan_id} also includes capability assessment
    plan_id = plan_data["id"]
    get_plan_res = client.get(f"/tasks/plans/{plan_id}")
    assert get_plan_res.status_code == 200
    get_data = get_plan_res.json()
    assert get_data["capability_assessment"] is not None
    assert get_data["capability_assessment"]["classification"] == "LIGHTWEIGHT"


def test_capability_provider_contract_and_configurable_thresholds(test_db):
    """An adapter can supply readings without coupling classification to its storage format."""
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    try:
        device = Device(id=str(uuid.uuid4()), name="Provider test", device_type="windows", is_active=True)
        db.add(device)
        db.commit()
        snapshot = _make_snapshot_payload(device.id)
        now = utc_now()

        class FakeProvider(capability_service.TelemetryProvider):
            def latest(self, device_id):
                assert device_id == device.id
                return capability_service.TelemetryReading(now, snapshot)

        assessment = capability_service.evaluate_device_capability(
            db,
            device.id,
            as_of=now,
            provider=FakeProvider(),
            thresholds=capability_service.CapabilityThresholds(min_ram_total_normal_gb=64),
        )
        assert assessment.classification == CapabilityClassification.LIGHTWEIGHT
        assert assessment.total_ram_gb == 32.0
        workload = capability_service.estimate_workload_requirements([], "ACTIONABLE", "INFORMATIONAL")
        planned = capability_service.apply_planning_recommendation(assessment, workload)
        assert planned.workload_estimate["kind"] == "ESTIMATE"
        assert planned.available_ram_gb == 24.0
    finally:
        db.close()


def test_provider_missing_and_stale_readings_fail_closed(test_db):
    TestingSessionLocal, _ = test_db
    db = TestingSessionLocal()
    device_id = str(uuid.uuid4())
    now = utc_now()
    try:
        db.add(Device(id=device_id, name="Freshness test", device_type="windows", is_active=True))
        db.commit()

        class EmptyProvider:
            def latest(self, _device_id):
                return None

        missing = capability_service.evaluate_device_capability(db, device_id, as_of=now, provider=EmptyProvider())
        assert missing.classification == CapabilityClassification.INSUFFICIENT_DATA

        class StaleProvider:
            def latest(self, _device_id):
                return capability_service.TelemetryReading(
                    now - timedelta(seconds=301), _make_snapshot_payload(device_id)
                )

        stale = capability_service.evaluate_device_capability(db, device_id, as_of=now, provider=StaleProvider())
        assert stale.classification == CapabilityClassification.INSUFFICIENT_DATA
        assert stale.is_stale is True
    finally:
        db.close()


@pytest.mark.parametrize("mutate", [
    lambda p: p["cpu"].update(percent_usage=float("nan")),
    lambda p: p["memory"].update(available_gb=40.0),
    lambda p: p["disk"].update(free_gb=-1.0),
    lambda p: p.pop("cpu"),
])
def test_missing_invalid_and_non_finite_metrics_are_insufficient_data(test_db, mutate):
    TestingSessionLocal, _ = test_db
    device_id = str(uuid.uuid4())
    payload = _make_snapshot_payload(device_id)
    mutate(payload)
    db = TestingSessionLocal()
    try:
        db.add(Device(id=device_id, name="Invalid reading", device_type="windows", is_active=True))
        db.add(TelemetrySnapshot(
            id=str(uuid.uuid4()), device_id=device_id, snapshot_json=json.dumps(payload, allow_nan=True),
            cpu_percent=10.0, memory_percent=50.0, disk_percent=20.0, timestamp=utc_now(),
        ))
        db.commit()
        assessment = capability_service.evaluate_device_capability(db, device_id)
    finally:
        db.close()
    assert assessment.classification == CapabilityClassification.INSUFFICIENT_DATA

