"""
Capability Service: Resource Capability Analyzer and Workload Classifier for Genesis Shadow.

Responsibilities:
- Evaluates trusted Windows telemetry to assess whether a proposed workload is suitable for the current machine.
- Deterministic workload classifications: NORMAL, LIGHTWEIGHT, DEFERRED, INSUFFICIENT_DATA.
- Enforces configurable thresholds via environment variables with safe defaults.
- Evaluates CPU utilization, total/available RAM, disk availability, battery charge (if present), and telemetry freshness.
- Treats stale, missing, invalid, or inconsistent telemetry as INSUFFICIENT_DATA.
- Strict security & truthfulness guarantees:
  * Never infers hardware capability from CPU usage alone.
  * Never invents or claims thermal measurements or battery health wear metrics when unavailable.
  * Deterministic Python-side rules that cannot be overridden by LLM output.
  * Read-only assessment: does not start or execute workloads.
"""

from datetime import datetime, timezone
from dataclasses import dataclass
import math
import json
import os
from typing import Any, Dict, List, Optional, Protocol, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from models import Device, TelemetrySnapshot, utc_now
from schemas import (
    CapabilityClassification,
    ResourceCapabilityAssessment,
)


class CapabilityThresholds:
    """Configurable thresholds for deterministic resource capability assessment."""

    def __init__(
        self,
        max_telemetry_age_seconds: Optional[float] = None,
        min_ram_total_normal_gb: Optional[float] = None,
        min_ram_available_normal_gb: Optional[float] = None,
        critical_ram_available_gb: Optional[float] = None,
        critical_ram_percent: Optional[float] = None,
        warning_ram_percent: Optional[float] = None,
        min_disk_free_normal_gb: Optional[float] = None,
        critical_disk_free_gb: Optional[float] = None,
        critical_disk_percent: Optional[float] = None,
        warning_disk_percent: Optional[float] = None,
        elevated_cpu_percent: Optional[float] = None,
        critical_cpu_percent: Optional[float] = None,
        critical_battery_percent: Optional[int] = None,
        low_battery_percent: Optional[int] = None,
    ):
        self.MAX_TELEMETRY_AGE_SECONDS = float(
            max_telemetry_age_seconds
            if max_telemetry_age_seconds is not None
            else os.getenv("GENESIS_CAPABILITY_MAX_TELEMETRY_AGE_SEC", "300.0")
        )
        self.MIN_RAM_TOTAL_NORMAL_GB = float(
            min_ram_total_normal_gb
            if min_ram_total_normal_gb is not None
            else os.getenv("GENESIS_CAPABILITY_MIN_RAM_TOTAL_NORMAL_GB", "4.0")
        )
        self.MIN_RAM_AVAILABLE_NORMAL_GB = float(
            min_ram_available_normal_gb
            if min_ram_available_normal_gb is not None
            else os.getenv("GENESIS_CAPABILITY_MIN_RAM_AVAILABLE_NORMAL_GB", "2.0")
        )
        self.CRITICAL_RAM_AVAILABLE_GB = float(
            critical_ram_available_gb
            if critical_ram_available_gb is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_RAM_AVAILABLE_GB", "0.5")
        )
        self.CRITICAL_RAM_PERCENT = float(
            critical_ram_percent
            if critical_ram_percent is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_RAM_PERCENT", "95.0")
        )
        self.WARNING_RAM_PERCENT = float(
            warning_ram_percent
            if warning_ram_percent is not None
            else os.getenv("GENESIS_CAPABILITY_WARNING_RAM_PERCENT", "85.0")
        )
        self.MIN_DISK_FREE_NORMAL_GB = float(
            min_disk_free_normal_gb
            if min_disk_free_normal_gb is not None
            else os.getenv("GENESIS_CAPABILITY_MIN_DISK_FREE_NORMAL_GB", "5.0")
        )
        self.CRITICAL_DISK_FREE_GB = float(
            critical_disk_free_gb
            if critical_disk_free_gb is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_DISK_FREE_GB", "1.0")
        )
        self.CRITICAL_DISK_PERCENT = float(
            critical_disk_percent
            if critical_disk_percent is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_DISK_PERCENT", "95.0")
        )
        self.WARNING_DISK_PERCENT = float(
            warning_disk_percent
            if warning_disk_percent is not None
            else os.getenv("GENESIS_CAPABILITY_WARNING_DISK_PERCENT", "88.0")
        )
        self.ELEVATED_CPU_PERCENT = float(
            elevated_cpu_percent
            if elevated_cpu_percent is not None
            else os.getenv("GENESIS_CAPABILITY_ELEVATED_CPU_PERCENT", "75.0")
        )
        self.CRITICAL_CPU_PERCENT = float(
            critical_cpu_percent
            if critical_cpu_percent is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_CPU_PERCENT", "92.0")
        )
        self.CRITICAL_BATTERY_PERCENT = int(
            critical_battery_percent
            if critical_battery_percent is not None
            else os.getenv("GENESIS_CAPABILITY_CRITICAL_BATTERY_PERCENT", "15")
        )
        self.LOW_BATTERY_PERCENT = int(
            low_battery_percent
            if low_battery_percent is not None
            else os.getenv("GENESIS_CAPABILITY_LOW_BATTERY_PERCENT", "25")
        )


DEFAULT_THRESHOLDS = CapabilityThresholds()


@dataclass(frozen=True)
class TelemetryReading:
    """Normalized measured telemetry supplied by a platform adapter."""
    captured_at: datetime
    metrics: Dict[str, Any]


class TelemetryProvider(Protocol):
    """Platform adapter contract; Android can implement this later without collection code here."""
    def latest(self, device_id: str) -> Optional[TelemetryReading]:
        ...


class WindowsTelemetryProvider(TelemetryProvider):
    """Reads persisted Windows agent snapshots. This adapter performs no collection itself."""

    def __init__(self, db: Session):
        self.db = db

    def latest(self, device_id: str) -> Optional[TelemetryReading]:
        row = (
            self.db.query(TelemetrySnapshot)
            .filter(TelemetrySnapshot.device_id == device_id)
            .order_by(TelemetrySnapshot.timestamp.desc())
            .first()
        )
        if row is None:
            return None
        try:
            payload = row.snapshot
            if not isinstance(payload, dict):
                return TelemetryReading(row.timestamp, {})
            captured = payload.get("captured_at")
            captured_at = datetime.fromisoformat(captured.replace("Z", "+00:00")) if isinstance(captured, str) else row.timestamp
            return TelemetryReading(captured_at, payload)
        except (TypeError, ValueError, AttributeError):
            return TelemetryReading(row.timestamp, {})


def validate_snapshot_data(data: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """
    Validates physical sanity and logical consistency of telemetry metrics.
    Returns (is_valid, error_reason).
    """
    if not isinstance(data, dict):
        return False, "Snapshot payload must be a JSON object"

    cpu = data.get("cpu")
    mem = data.get("memory")
    disk = data.get("disk")

    if not isinstance(cpu, dict) or not isinstance(mem, dict) or not isinstance(disk, dict):
        return False, "Snapshot missing mandatory cpu, memory, or disk objects"

    # CPU sanity
    cpu_usage = cpu.get("percent_usage")
    cores = cpu.get("logical_cores")
    if cpu_usage is None or isinstance(cpu_usage, bool) or not isinstance(cpu_usage, (int, float)) or not math.isfinite(cpu_usage) or not (0.0 <= cpu_usage <= 100.0):
        return False, f"Invalid CPU percent_usage: {cpu_usage} (must be between 0.0 and 100.0)"
    if cores is None or isinstance(cores, bool) or not isinstance(cores, int) or cores < 1:
        return False, f"Invalid logical_cores: {cores} (must be integer >= 1)"

    # Memory sanity and consistency
    total_ram = mem.get("total_gb")
    avail_ram = mem.get("available_gb")
    mem_used = mem.get("used_gb")
    mem_pct = mem.get("percent_used")

    if total_ram is None or isinstance(total_ram, bool) or not isinstance(total_ram, (int, float)) or not math.isfinite(total_ram) or total_ram <= 0.0:
        return False, f"Invalid total RAM: {total_ram} GB (must be > 0.0)"
    if avail_ram is None or isinstance(avail_ram, bool) or not isinstance(avail_ram, (int, float)) or not math.isfinite(avail_ram) or avail_ram < 0.0:
        return False, f"Invalid available RAM: {avail_ram} GB (must be >= 0.0)"
    if mem_pct is None or isinstance(mem_pct, bool) or not isinstance(mem_pct, (int, float)) or not math.isfinite(mem_pct) or not (0.0 <= mem_pct <= 100.0):
        return False, f"Invalid memory percent_used: {mem_pct} (must be between 0.0 and 100.0)"

    # Physical consistency check: available cannot exceed total (with 5% float tolerance)
    if mem_used is None or isinstance(mem_used, bool) or not isinstance(mem_used, (int, float)) or not math.isfinite(mem_used) or mem_used < 0.0:
        return False, f"Invalid used RAM: {mem_used} GB"
    if (avail_ram > total_ram or abs(total_ram - avail_ram - mem_used) > 0.1
            or abs((total_ram - avail_ram) / total_ram * 100.0 - mem_pct) > 2.0):
        return False, "Inconsistent RAM: total, available, used, and percent-used values do not agree"

    # Disk sanity and consistency
    disk_total = disk.get("total_gb")
    disk_free = disk.get("free_gb")
    disk_used = disk.get("used_gb")
    disk_pct = disk.get("percent_used")

    if disk_total is None or isinstance(disk_total, bool) or not isinstance(disk_total, (int, float)) or not math.isfinite(disk_total) or disk_total <= 0.0:
        return False, f"Invalid disk total_gb: {disk_total} GB (must be > 0.0)"
    if disk_free is None or isinstance(disk_free, bool) or not isinstance(disk_free, (int, float)) or not math.isfinite(disk_free) or disk_free < 0.0:
        return False, f"Invalid disk free_gb: {disk_free} GB (must be >= 0.0)"
    if disk_pct is None or isinstance(disk_pct, bool) or not isinstance(disk_pct, (int, float)) or not math.isfinite(disk_pct) or not (0.0 <= disk_pct <= 100.0):
        return False, f"Invalid disk percent_used: {disk_pct} (must be between 0.0 and 100.0)"
    if disk_used is None or isinstance(disk_used, bool) or not isinstance(disk_used, (int, float)) or not math.isfinite(disk_used) or disk_used < 0.0:
        return False, f"Invalid disk used_gb: {disk_used} GB"

    if (disk_free > disk_total or abs(disk_total - disk_free - disk_used) > 0.1
            or abs((disk_total - disk_free) / disk_total * 100.0 - disk_pct) > 2.0):
        return False, "Inconsistent disk: total, free, used, and percent-used values do not agree"

    # Battery sanity (if present)
    bat = data.get("battery")
    if bat is not None and isinstance(bat, dict):
        bat_pct = bat.get("percent")
        if bat_pct is not None:
            if isinstance(bat_pct, bool) or not isinstance(bat_pct, int) or not (0 <= bat_pct <= 100):
                return False, f"Invalid battery percent: {bat_pct} (must be integer 0-100)"
        plugged = bat.get("is_plugged_in")
        if plugged is not None and not isinstance(plugged, bool):
            return False, "Invalid battery is_plugged_in (must be boolean or unavailable)"
    elif bat is not None:
        return False, "Invalid battery telemetry (must be an object or unavailable)"

    return True, None


def evaluate_device_capability(
    db: Session,
    device_id: str,
    as_of: Optional[datetime] = None,
    thresholds: Optional[CapabilityThresholds] = None,
    provider: Optional[TelemetryProvider] = None,
) -> ResourceCapabilityAssessment:
    """
    Evaluates hardware capability and workload suitability using trusted Windows telemetry.

    Deterministic Classifications:
    - NORMAL: Sufficient CPU headroom, plenty of RAM, healthy disk space, and safe power.
    - LIGHTWEIGHT: Moderate memory, disk, CPU, or battery constraint; suitable for low-footprint tasks.
    - DEFERRED: Critical resource pressure (OOM risk, disk exhaustion, or critical battery on DC).
    - INSUFFICIENT_DATA: Missing, stale, invalid, or inconsistent telemetry.
    """
    cfg = thresholds or DEFAULT_THRESHOLDS
    eval_time = as_of or utc_now()

    # 1. Verify device registration
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{device_id}' is not registered."
        )

    # 2. Retrieve latest snapshot
    reading = (provider or WindowsTelemetryProvider(db)).latest(device_id)

    if not reading:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.INSUFFICIENT_DATA,
            telemetry_freshness_seconds=None,
            is_stale=False,
            reasons=[f"No telemetry snapshots found for device '{device_id}'."],
            recommendations=["Run the Windows Telemetry Agent to collect and submit hardware metrics."],
            workload_suitability="Workload suitability cannot be assessed: no telemetry recorded.",
            evaluated_at=eval_time
        )

    # 3. Check telemetry freshness
    snap_time = reading.captured_at
    if not isinstance(snap_time, datetime):
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.INSUFFICIENT_DATA,
            telemetry_freshness_seconds=None,
            is_stale=False,
            reasons=["Telemetry snapshot timestamp is invalid."],
            recommendations=["Submit a snapshot with a valid capture timestamp."],
            workload_suitability="Workload suitability cannot be assessed: invalid telemetry timestamp.",
            evaluated_at=eval_time,
        )
    if snap_time.tzinfo is None:
        snap_time = snap_time.replace(tzinfo=timezone.utc)
    freshness_seconds = (eval_time - snap_time).total_seconds()

    # Clock skew in future
    if freshness_seconds < -30.0:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.INSUFFICIENT_DATA,
            telemetry_freshness_seconds=round(freshness_seconds, 1),
            is_stale=False,
            reasons=["Telemetry snapshot timestamp is in the future. Clock synchronization error detected."],
            recommendations=["Synchronize system clock on Windows host machine."],
            workload_suitability="Workload suitability cannot be assessed: invalid telemetry timestamp.",
            evaluated_at=eval_time
        )

    # Stale telemetry
    if freshness_seconds > cfg.MAX_TELEMETRY_AGE_SECONDS:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.INSUFFICIENT_DATA,
            telemetry_freshness_seconds=round(freshness_seconds, 1),
            is_stale=True,
            reasons=[
                f"Telemetry snapshot is stale ({freshness_seconds:.1f}s old, exceeding maximum freshness threshold of {cfg.MAX_TELEMETRY_AGE_SECONDS:.1f}s)."
            ],
            recommendations=["Submit an updated telemetry snapshot from the Windows agent before assessing workloads."],
            workload_suitability="Workload suitability cannot be assessed: telemetry is stale.",
            evaluated_at=eval_time
        )

    # 4. Check snapshot payload validity and physical consistency
    raw_snapshot = reading.metrics
    is_valid, validation_err = validate_snapshot_data(raw_snapshot)
    if not is_valid:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.INSUFFICIENT_DATA,
            telemetry_freshness_seconds=round(max(0.0, freshness_seconds), 1),
            is_stale=False,
            reasons=[f"Telemetry snapshot contains invalid or inconsistent hardware metrics: {validation_err}"],
            recommendations=["Verify that the Windows telemetry agent reports accurate and bounded hardware metrics."],
            workload_suitability="Workload suitability cannot be assessed: corrupted or invalid telemetry.",
            evaluated_at=eval_time
        )

    # 5. Extract verified metrics
    cpu = raw_snapshot.get("cpu", {})
    mem = raw_snapshot.get("memory", {})
    disk = raw_snapshot.get("disk", {})
    bat = raw_snapshot.get("battery") or {}

    cpu_pct = float(cpu.get("percent_usage", 0.0))
    cores = int(cpu.get("logical_cores", 1))
    total_ram = float(mem.get("total_gb", 0.0))
    avail_ram = float(mem.get("available_gb", 0.0))
    ram_pct = float(mem.get("percent_used", 0.0))
    disk_total = float(disk.get("total_gb", 0.0))
    disk_free = float(disk.get("free_gb", 0.0))
    disk_pct = float(disk.get("percent_used", 0.0))

    bat_pct = bat.get("percent") if bat else None
    is_plugged = bat.get("is_plugged_in") if bat else None
    bat_status = bat.get("status") if bat else "unknown"

    deferred_reasons: List[str] = []
    deferred_recs: List[str] = []

    # 6. Evaluate DEFERRED triggers (Critical resource pressure)
    # Critical RAM exhaustion
    if avail_ram < cfg.CRITICAL_RAM_AVAILABLE_GB or ram_pct >= cfg.CRITICAL_RAM_PERCENT:
        deferred_reasons.append(
            f"Critical RAM pressure: {avail_ram:.2f} GB available out of {total_ram:.2f} GB ({ram_pct:.1f}% used). System is at risk of OOM crashes or thrashing."
        )
        deferred_recs.append("Close memory-intensive applications or defer execution until RAM headroom is restored.")

    # Critical Disk exhaustion
    if disk_free < cfg.CRITICAL_DISK_FREE_GB or disk_pct >= cfg.CRITICAL_DISK_PERCENT:
        deferred_reasons.append(
            f"Critical disk space exhaustion: {disk_free:.2f} GB free out of {disk_total:.2f} GB ({disk_pct:.1f}% full). Disk write operations may fail."
        )
        deferred_recs.append("Free disk space on host machine before scheduling file-based workloads.")

    # Critical Battery on battery power (DC)
    if bat_pct is not None and is_plugged is False and bat_pct <= cfg.CRITICAL_BATTERY_PERCENT:
        deferred_reasons.append(
            f"Critical low battery ({bat_pct}%) running on battery power. Machine is at risk of unexpected power cutoff."
        )
        deferred_recs.append("Connect Windows laptop to AC power adapter before initiating workloads.")

    # Severe combined contention (CPU pegged AND RAM high)
    # NOTE: CPU usage alone NEVER infers hardware capability. We only defer if high CPU is accompanied by high memory contention.
    if cpu_pct >= cfg.CRITICAL_CPU_PERCENT and ram_pct >= cfg.WARNING_RAM_PERCENT:
        deferred_reasons.append(
            f"Severe resource contention: CPU pegged at {cpu_pct:.1f}% while memory usage is elevated at {ram_pct:.1f}%."
        )
        deferred_recs.append("Defer active task planning until background compilation or rendering processes conclude.")

    if deferred_reasons:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.DEFERRED,
            cpu_percent=cpu_pct,
            logical_cores=cores,
            total_ram_gb=total_ram,
            available_ram_gb=avail_ram,
            ram_percent_used=ram_pct,
            disk_total_gb=disk_total,
            disk_free_gb=disk_free,
            disk_percent_used=disk_pct,
            battery_percent=bat_pct,
            is_plugged_in=is_plugged,
            battery_status=bat_status,
            telemetry_freshness_seconds=round(max(0.0, freshness_seconds), 1),
            is_stale=False,
            reasons=deferred_reasons,
            recommendations=deferred_recs,
            workload_suitability="DEFERRED: Host machine is under critical resource pressure. Workloads must be deferred.",
            evaluated_at=eval_time
        )

    # 7. Evaluate LIGHTWEIGHT triggers (Moderate resource or hardware constraints)
    light_reasons: List[str] = []
    light_recs: List[str] = []

    # Total RAM hardware capacity constraint
    if total_ram < cfg.MIN_RAM_TOTAL_NORMAL_GB:
        light_reasons.append(
            f"Hardware capacity constraint: Total RAM is {total_ram:.2f} GB (below recommended {cfg.MIN_RAM_TOTAL_NORMAL_GB:.1f} GB for standard workloads)."
        )
        light_recs.append("Restrict plans to lightweight subtasks to avoid pagefile swapping.")

    # Available RAM constraint
    if avail_ram < cfg.MIN_RAM_AVAILABLE_NORMAL_GB or ram_pct >= cfg.WARNING_RAM_PERCENT:
        light_reasons.append(
            f"Moderate RAM pressure: {avail_ram:.2f} GB available ({ram_pct:.1f}% used)."
        )
        light_recs.append("Keep task plans lightweight or execute subtasks sequentially.")

    # Disk headroom constraint
    if disk_free < cfg.MIN_DISK_FREE_NORMAL_GB or disk_pct >= cfg.WARNING_DISK_PERCENT:
        light_reasons.append(
            f"Constrained disk headroom: {disk_free:.2f} GB free ({disk_pct:.1f}% used)."
        )
        light_recs.append("Avoid heavy file writes or large directory scans.")

    # Battery low on battery power
    if bat_pct is not None and is_plugged is False and bat_pct <= cfg.LOW_BATTERY_PERCENT:
        light_reasons.append(
            f"Low battery ({bat_pct}%) discharging on battery power."
        )
        light_recs.append("Connect AC charger or restrict execution to lightweight operations.")

    # Elevated active processor load
    # Explicit architectural note: High CPU indicates dynamic transient load, NOT insufficient hardware capability.
    if cpu_pct >= cfg.ELEVATED_CPU_PERCENT:
        light_reasons.append(
            f"Elevated processor load ({cpu_pct:.1f}% across {cores} logical threads). Physical capacity ({total_ram:.1f} GB RAM) is intact, but active load advises lighter immediate scheduling."
        )
        light_recs.append("Schedule lightweight subtasks or stagger execution to prevent thermal throttling.")

    if light_reasons:
        return ResourceCapabilityAssessment(
            device_id=device_id,
            classification=CapabilityClassification.LIGHTWEIGHT,
            cpu_percent=cpu_pct,
            logical_cores=cores,
            total_ram_gb=total_ram,
            available_ram_gb=avail_ram,
            ram_percent_used=ram_pct,
            disk_total_gb=disk_total,
            disk_free_gb=disk_free,
            disk_percent_used=disk_pct,
            battery_percent=bat_pct,
            is_plugged_in=is_plugged,
            battery_status=bat_status,
            telemetry_freshness_seconds=round(max(0.0, freshness_seconds), 1),
            is_stale=False,
            reasons=light_reasons,
            recommendations=light_recs,
            workload_suitability="LIGHTWEIGHT: System has limited headroom or active load. Suitable for lightweight or sequential operations.",
            evaluated_at=eval_time
        )

    # 8. Healthy state -> NORMAL
    normal_reasons = [
        f"Optimal hardware envelope: {avail_ram:.2f} GB free RAM out of {total_ram:.2f} GB ({ram_pct:.1f}% used), "
        f"{disk_free:.2f} GB free disk ({disk_pct:.1f}% used), processor load normal at {cpu_pct:.1f}% across {cores} cores."
    ]
    if bat_pct is not None:
        power_str = "connected to AC power" if is_plugged else f"discharging on battery at {bat_pct}%"
        normal_reasons.append(f"Power status: {power_str}.")

    return ResourceCapabilityAssessment(
        device_id=device_id,
        classification=CapabilityClassification.NORMAL,
        cpu_percent=cpu_pct,
        logical_cores=cores,
        total_ram_gb=total_ram,
        available_ram_gb=avail_ram,
        ram_percent_used=ram_pct,
        disk_total_gb=disk_total,
        disk_free_gb=disk_free,
        disk_percent_used=disk_pct,
        battery_percent=bat_pct,
        is_plugged_in=is_plugged,
        battery_status=bat_status,
        telemetry_freshness_seconds=round(max(0.0, freshness_seconds), 1),
        is_stale=False,
        reasons=normal_reasons,
        recommendations=["System resources are optimal. Machine is capable of handling standard and multi-step task workloads."],
        workload_suitability="NORMAL: Machine has sufficient processor, memory, storage, and power headroom for standard task execution.",
        evaluated_at=eval_time
    )


def estimate_workload_requirements(
    subtasks: List[Any],
    intent: str,
    risk_level: str
) -> Dict[str, Any]:
    """
    Estimates proposed task workload resource requirements using explicit deterministic rules.
    Does NOT invoke or rely on LLM for resource calculation.
    """
    count = len(subtasks)
    action_types: List[str] = []

    for st in subtasks:
        act = None
        if hasattr(st, "action_type"):
            act = getattr(st, "action_type")
        elif isinstance(st, dict):
            act = st.get("action_type")
        if act:
            action_types.append(str(act).lower())

    has_app_launch = any(a == "launch_app" for a in action_types)
    has_file_write = any(a == "create_file" for a in action_types)
    has_folder_list = any(a == "list_selected_folder" for a in action_types)

    # Deterministic workload categorization rules
    if count >= 4 or (len(action_types) >= 2 and has_app_launch) or risk_level == "CONSEQUENTIAL":
        tier = "HEAVY"
        estimated_ram_gb = 2.0
        concurrency_recommendation = "Execute subtasks sequentially; avoid parallel execution."
    elif count >= 2 or len(action_types) >= 1 or has_app_launch or has_file_write:
        tier = "MODERATE"
        estimated_ram_gb = 1.0
        concurrency_recommendation = "Standard sequential execution."
    else:
        tier = "LIGHTWEIGHT"
        estimated_ram_gb = 0.25
        concurrency_recommendation = "Lightweight execution footprint."

    return {
        "tier": tier,
        "subtasks_count": count,
        "action_subtasks_count": len(action_types),
        "action_types": action_types,
        "has_app_launch": has_app_launch,
        "has_file_write": has_file_write,
        "has_folder_list": has_folder_list,
        "estimated_ram_gb": estimated_ram_gb,
        "concurrency_recommendation": concurrency_recommendation
    }


def apply_planning_recommendation(
    capability: ResourceCapabilityAssessment,
    workload: Dict[str, Any]
) -> ResourceCapabilityAssessment:
    """
    Synthesizes capability assessment with workload estimation to produce actionable planning recommendations.
    Never mutates or overwrites deterministic capability checks.
    """
    tier = workload.get("tier", "LIGHTWEIGHT")
    subtask_count = workload.get("subtasks_count", 0)
    capability.workload_estimate = {
        "kind": "ESTIMATE",
        "method": "deterministic planning heuristic; not measured device telemetry",
        "tier": tier,
        "subtasks_count": subtask_count,
        "estimated_ram_gb": workload.get("estimated_ram_gb"),
        "concurrency_recommendation": workload.get("concurrency_recommendation"),
    }

    if capability.classification == CapabilityClassification.DEFERRED:
        suitability = (
            f"Workload execution should be DEFERRED. System resources on device '{capability.device_id}' "
            f"are in a critical state ({'; '.join(capability.reasons)}). Workload tier is {tier} ({subtask_count} subtasks). "
            f"Execution must be deferred to prevent instability."
        )
        rec = "Defer workload execution until host machine resources recover or AC power is connected."
        capability.recommendations.append(rec)
        capability.workload_suitability = suitability

    elif capability.classification == CapabilityClassification.LIGHTWEIGHT:
        if tier in ("HEAVY", "MODERATE"):
            suitability = (
                f"Workload ({tier} tier, {subtask_count} subtasks) exceeds recommended capacity for current system headroom. "
                f"Host is constrained ({'; '.join(capability.reasons)}). "
                f"Recommend decomposing into smaller independent subtasks and executing sequentially."
            )
            rec = "Break complex plan into smaller individual subtasks and execute sequentially to preserve responsiveness."
        else:
            suitability = (
                f"Workload ({tier} tier, {subtask_count} subtasks) is within lightweight system capacity."
            )
            rec = "Proceed with lightweight sequential execution."
        capability.recommendations.append(rec)
        capability.workload_suitability = suitability

    elif capability.classification == CapabilityClassification.INSUFFICIENT_DATA:
        suitability = (
            f"Workload suitability cannot be deterministically verified: {'; '.join(capability.reasons)}."
        )
        rec = "Capture and submit fresh telemetry from the Windows agent before scheduling intensive actions."
        capability.recommendations.append(rec)
        capability.workload_suitability = suitability

    elif capability.classification == CapabilityClassification.NORMAL:
        suitability = (
            f"System resources are healthy. Machine is fully capable of executing proposed {tier} workload ({subtask_count} subtasks)."
        )
        rec = "System is optimal for standard task plan execution."
        capability.recommendations.append(rec)
        capability.workload_suitability = suitability

    return capability
