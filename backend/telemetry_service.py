"""
Telemetry Service and AI Explanation Engine for Genesis Shadow.

Handles:
- Validation and persistence of hardware and OS telemetry snapshots.
- Immutable audit logging of telemetry events.
- AI diagnostic evaluation: translates raw hardware metrics into clear,
  natural-language explanations, warnings, and proactive maintenance advice.
"""

from datetime import datetime, timezone
import json
from typing import List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from models import Device, TelemetrySnapshot, utc_now
from schemas import (
    TelemetrySnapshotCreate,
    TelemetryExplanation,
)
from approval_service import log_audit_event


def record_telemetry_snapshot(
    db: Session,
    device_id: str,
    snapshot_in: TelemetrySnapshotCreate
) -> TelemetrySnapshot:
    """
    Validates and stores a new telemetry snapshot from a registered device.
    """
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{device_id}' is not registered. Register the device before submitting telemetry."
        )

    if snapshot_in.device_id != device_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mismatched device_id: payload contains '{snapshot_in.device_id}', but path specifies '{device_id}'."
        )

    battery_p = snapshot_in.battery.percent if snapshot_in.battery else None
    is_charging = snapshot_in.battery.is_plugged_in if snapshot_in.battery else None

    # Serialize complete validated snapshot payload
    raw_dict = snapshot_in.model_dump(mode="json")

    telemetry = TelemetrySnapshot(
        id=str(uuid.uuid4()),
        device_id=device.id,
        snapshot_json=json.dumps(raw_dict),
        cpu_percent=round(snapshot_in.cpu.percent_usage, 1),
        memory_percent=round(snapshot_in.memory.percent_used, 1),
        battery_percent=battery_p,
        is_charging=is_charging,
        disk_percent=round(snapshot_in.disk.percent_used, 1),
        timestamp=utc_now()
    )

    db.add(telemetry)
    db.commit()
    db.refresh(telemetry)

    log_audit_event(
        db=db,
        event_type="TELEMETRY_SNAPSHOT_RECORDED",
        actor=f"agent:{device.device_type}",
        details={
            "device_id": device.id,
            "cpu_percent": telemetry.cpu_percent,
            "memory_percent": telemetry.memory_percent,
            "battery_percent": telemetry.battery_percent,
            "disk_percent": telemetry.disk_percent
        }
    )

    return telemetry


def get_latest_telemetry(db: Session, device_id: str) -> TelemetrySnapshot:
    """Retrieves the most recently recorded telemetry snapshot for a device."""
    telemetry = db.query(TelemetrySnapshot)\
        .filter(TelemetrySnapshot.device_id == device_id)\
        .order_by(TelemetrySnapshot.timestamp.desc())\
        .first()

    if not telemetry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No telemetry snapshots found for device '{device_id}'. Run the Windows Telemetry Agent first."
        )

    return telemetry


def explain_device_telemetry(db: Session, device_id: str) -> TelemetryExplanation:
    """
    AI Diagnostic Synthesizer:
    Translates raw telemetry metrics into an insightful, natural-language explanation
    of laptop health, performance bottlenecks, and battery lifespan advice.
    """
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{device_id}' not found."
        )

    telemetry = get_latest_telemetry(db, device_id)
    data = telemetry.snapshot

    cpu = data.get("cpu", {})
    mem = data.get("memory", {})
    disk = data.get("disk", {})
    bat = data.get("battery", {})
    sys_info = data.get("system", {})

    cpu_pct = cpu.get("percent_usage", 0.0)
    cores = cpu.get("logical_cores", 4)
    mem_pct = mem.get("percent_used", 0.0)
    avail_gb = mem.get("available_gb", 0.0)
    total_mem = mem.get("total_gb", 0.0)
    disk_pct = disk.get("percent_used", 0.0)
    disk_free = disk.get("free_gb", 0.0)
    uptime = sys_info.get("uptime_hours", 0.0)
    bat_pct = bat.get("percent") if bat else None
    is_plugged = bat.get("is_plugged_in") if bat else None
    bat_status = bat.get("status") if bat else "unknown"

    # 1. Health rating calculation
    critical_triggers = (
        cpu_pct > 92.0 or
        mem_pct > 92.0 or
        disk_pct > 95.0 or
        (bat_pct is not None and bat_pct < 10 and not is_plugged)
    )
    warning_triggers = (
        cpu_pct > 75.0 or
        mem_pct > 80.0 or
        disk_pct > 85.0 or
        (bat_pct is not None and bat_pct < 20 and not is_plugged) or
        uptime > 168.0  # Over 7 days without reboot
    )

    if critical_triggers:
        rating = "CRITICAL"
    elif warning_triggers:
        rating = "ATTENTION_NEEDED"
    elif cpu_pct <= 40.0 and mem_pct <= 65.0 and disk_pct <= 75.0:
        rating = "OPTIMAL"
    else:
        rating = "GOOD"

    # 2. Key findings analysis
    findings: List[str] = []
    recommendations: List[str] = []

    # CPU Assessment
    if cpu_pct < 20.0:
        cpu_narrative = f"Processor load is exceptionally light at {cpu_pct}%, with all {cores} logical threads idling smoothly."
    elif cpu_pct < 60.0:
        cpu_narrative = f"Processor load is well balanced at {cpu_pct}% across {cores} cores, typical for standard productivity workloads."
    elif cpu_pct < 85.0:
        cpu_narrative = f"Processor load is moderately elevated at {cpu_pct}%. Several background tasks or heavy threads are active."
        findings.append(f"Elevated CPU usage detected ({cpu_pct}% across {cores} cores).")
        recommendations.append("Check Task Manager for background processes consuming disproportionate CPU time.")
    else:
        cpu_narrative = f"Processor is heavily pegged at {cpu_pct}%. Sustained high load may cause thermal throttling and fan noise."
        findings.append(f"High CPU utilization alert ({cpu_pct}%). System may experience thermal throttling.")
        recommendations.append("Identify and pause resource-intensive tasks or background renderers.")

    # Memory Assessment
    if mem_pct < 55.0:
        mem_narrative = f"RAM usage is lean at {mem_pct}% ({avail_gb} GB free out of {total_mem} GB). Ample headroom remains for heavy multitasking."
    elif mem_pct < 80.0:
        mem_narrative = f"RAM usage is normal at {mem_pct}% ({avail_gb} GB free out of {total_mem} GB). System memory is comfortably sufficient."
    elif mem_pct < 90.0:
        mem_narrative = f"RAM usage is high at {mem_pct}% ({avail_gb} GB free remaining). You are approaching physical memory limits."
        findings.append(f"High memory consumption: {mem_pct}% used, only {avail_gb} GB remaining.")
        recommendations.append("Close unneeded browser tabs or memory-heavy applications to avoid pagefile swapping.")
    else:
        mem_narrative = f"RAM usage is critical at {mem_pct}% ({avail_gb} GB free remaining). Windows is likely actively swapping to disk pagefile."
        findings.append(f"Critical RAM pressure: {mem_pct}% utilized.")
        recommendations.append("Immediately close high-footprint processes to avoid UI freezes or out-of-memory crashes.")

    perf_analysis = f"{cpu_narrative} {mem_narrative}"

    # Battery Assessment
    battery_analysis: Optional[str] = None
    if bat_pct is not None:
        if is_plugged:
            if bat_pct >= 95:
                battery_analysis = f"Battery is fully charged at {bat_pct}% and operating on AC power."
            else:
                battery_analysis = f"Battery is currently charging at {bat_pct}% on AC power."
        else:
            if bat_pct < 15:
                battery_analysis = f"Battery is critically low at {bat_pct}% and running on battery power! Shutdown imminent without AC adapter."
                findings.append(f"Battery critically low ({bat_pct}%).")
                recommendations.append("Connect your Windows laptop to AC power immediately.")
            elif bat_pct < 25:
                battery_analysis = f"Battery is low at {bat_pct}% and discharging. Connect AC power soon."
                findings.append(f"Low battery warning ({bat_pct}% discharging).")
                recommendations.append("Plug in the charger to sustain productivity.")
            else:
                battery_analysis = f"Battery is in good condition at {bat_pct}%, discharging under standard mobile use."
    else:
        battery_analysis = "No battery detected (desktop workstation or virtual environment)."

    # Storage Assessment
    if disk_pct < 70.0:
        storage_analysis = f"Drive {disk.get('drive', 'C:')} has generous capacity with {disk_free} GB free ({round(100 - disk_pct, 1)}% available)."
    elif disk_pct < 85.0:
        storage_analysis = f"Drive {disk.get('drive', 'C:')} is {disk_pct}% full ({disk_free} GB free). Storage headroom is adequate."
    elif disk_pct < 92.0:
        storage_analysis = f"Drive {disk.get('drive', 'C:')} is {disk_pct}% full ({disk_free} GB free). Space is getting constrained."
        findings.append(f"Low free storage on {disk.get('drive', 'C:')}: only {disk_free} GB ({round(100 - disk_pct, 1)}%) remaining.")
        recommendations.append("Run Windows Storage Sense or clean up the Downloads folder.")
    else:
        storage_analysis = f"Drive {disk.get('drive', 'C:')} is critically full at {disk_pct}% ({disk_free} GB free). Windows updates and temp files may fail."
        findings.append(f"Storage critical: {disk.get('drive', 'C:')} is {disk_pct}% full.")
        recommendations.append("Immediately clear disk space or uninstall unused applications.")

    # Uptime Assessment
    if uptime > 168.0:
        days = round(uptime / 24, 1)
        findings.append(f"Laptop has been powered on continuously for {days} days ({uptime} hours).")
        recommendations.append("Consider restarting your Windows laptop to flush cached memory and apply pending updates.")
    else:
        findings.append(f"System uptime is healthy at {uptime} hours on {sys_info.get('os_name', 'Windows')} {sys_info.get('os_release', '11')}.")

    # Executive Summary
    host = sys_info.get("hostname", "your laptop")
    if rating == "OPTIMAL":
        summary = (
            f"Your Windows laptop ('{host}') is in peak operating condition. "
            f"Processor and memory are lightly loaded, storage has abundant space ({disk_free} GB free), "
            f"and thermal and hardware metrics are within ideal margins."
        )
    elif rating == "GOOD":
        summary = (
            f"Your Windows laptop ('{host}') is performing reliably under normal operating loads. "
            f"Hardware resources are steady with {mem_pct}% RAM in use and {disk_free} GB free storage."
        )
    elif rating == "ATTENTION_NEEDED":
        summary = (
            f"Your Windows laptop ('{host}') has one or more operational metrics requiring attention. "
            f"Review the observations below to maintain smooth responsiveness."
        )
    else:
        summary = (
            f"Your Windows laptop ('{host}') is under critical strain! Urgent user intervention is recommended "
            f"to prevent performance degradation, unresponsiveness, or unexpected shutdown."
        )

    if not recommendations:
        recommendations.append("No immediate action required. All monitored subsystems are operating stably.")

    return TelemetryExplanation(
        device_id=device.id,
        device_name=device.name,
        health_rating=rating,
        summary=summary,
        key_findings=findings,
        battery_analysis=battery_analysis,
        performance_analysis=perf_analysis,
        storage_analysis=storage_analysis,
        recommendations=recommendations,
        timestamp=utc_now()
    )
