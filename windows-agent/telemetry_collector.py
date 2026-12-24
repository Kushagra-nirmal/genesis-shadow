"""
Windows Telemetry Collector for Genesis Shadow.

Security & Architecture Guarantees:
- Pure user-space: Requires NO administrator or SYSTEM privileges.
- Read-only diagnostics: Cannot alter device state, write unauthorized files, or modify registry.
- Zero external dependencies: Uses native Windows Win32 API via ctypes and standard library.
"""

from datetime import datetime, timezone
import ctypes
import os
import platform
import shutil
import socket
import time
from typing import Any, Dict, Optional


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint),
        ("dwHighDateTime", ctypes.c_uint),
    ]


def _filetime_to_int(ft: FILETIME) -> int:
    return (ft.dwHighDateTime << 32) + ft.dwLowDateTime


def get_cpu_usage(sample_duration: float = 0.1) -> float:
    """Calculates instantaneous CPU usage percentage using Win32 GetSystemTimes."""
    idle1, kernel1, user1 = FILETIME(), FILETIME(), FILETIME()
    idle2, kernel2, user2 = FILETIME(), FILETIME(), FILETIME()

    kernel32 = ctypes.windll.kernel32
    if not kernel32.GetSystemTimes(ctypes.byref(idle1), ctypes.byref(kernel1), ctypes.byref(user1)):
        raise RuntimeError("Windows did not provide the initial CPU usage sample.")

    time.sleep(sample_duration)

    if not kernel32.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kernel2), ctypes.byref(user2)):
        raise RuntimeError("Windows did not provide the final CPU usage sample.")

    idle = _filetime_to_int(idle2) - _filetime_to_int(idle1)
    kernel = _filetime_to_int(kernel2) - _filetime_to_int(kernel1)
    user = _filetime_to_int(user2) - _filetime_to_int(user1)

    total = kernel + user
    if total <= 0:
        raise RuntimeError("Windows returned an invalid CPU usage sample.")

    usage = (total - idle) * 100.0 / total
    return max(0.0, min(100.0, round(usage, 1)))


def get_memory_info() -> Dict[str, Any]:
    """Retrieves physical RAM statistics using Win32 GlobalMemoryStatusEx."""
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        raise RuntimeError("Windows did not provide physical memory telemetry.")

    total_gb = round(stat.ullTotalPhys / (1024 ** 3), 2)
    avail_gb = round(stat.ullAvailPhys / (1024 ** 3), 2)
    used_gb = round(total_gb - avail_gb, 2)
    percent_used = float(stat.dwMemoryLoad)

    return {
        "total_gb": total_gb,
        "available_gb": avail_gb,
        "used_gb": used_gb,
        "percent_used": percent_used,
    }


def get_battery_info() -> Optional[Dict[str, Any]]:
    """Retrieves battery percentage and power line state using Win32 GetSystemPowerStatus."""
    power = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
        return None

    # BatteryLifePercent is 255 if unknown / no battery
    raw_percent = power.BatteryLifePercent
    if raw_percent == 255:
        return {
            "percent": None,
            "is_plugged_in": power.ACLineStatus == 1,
            "status": "not_present"
        }

    is_plugged = (power.ACLineStatus == 1)
    # BatteryFlag: 1 = High, 2 = Low, 4 = Critical, 8 = Charging, 128 = No system battery
    if power.BatteryFlag & 8:
        status_str = "charging"
    elif is_plugged:
        status_str = "full" if raw_percent >= 98 else "plugged_in"
    else:
        status_str = "discharging"

    return {
        "percent": int(raw_percent),
        "is_plugged_in": is_plugged,
        "status": status_str,
    }


def get_disk_info(drive_letter: str = "C:") -> Dict[str, Any]:
    """Retrieves disk capacity and usage for the specified drive letter."""
    path = f"{drive_letter}\\" if not drive_letter.endswith("\\") else drive_letter
    try:
        du = shutil.disk_usage(path)
        total_gb = round(du.total / (1024 ** 3), 2)
        free_gb = round(du.free / (1024 ** 3), 2)
        used_gb = round((du.total - du.free) / (1024 ** 3), 2)
        percent_used = round((used_gb / total_gb) * 100.0, 1) if total_gb > 0 else 0.0
        return {
            "drive": drive_letter.rstrip("\\"),
            "total_gb": total_gb,
            "free_gb": free_gb,
            "used_gb": used_gb,
            "percent_used": percent_used,
        }
    except OSError as exc:
        raise RuntimeError(f"Windows did not provide disk telemetry for {drive_letter}.") from exc


def get_system_info() -> Dict[str, Any]:
    """Retrieves OS metadata, hostname, and system uptime."""
    uptime_ms = ctypes.windll.kernel32.GetTickCount64()
    uptime_hours = round(uptime_ms / (1000 * 3600), 2)

    return {
        "os_name": platform.system() or "Windows",
        "os_release": platform.release() or "11",
        "os_version": platform.version() or "10.0",
        "hostname": socket.gethostname() or "Windows-Host",
        "uptime_hours": uptime_hours,
    }


def collect_system_snapshot(device_id: str = "local-windows-device") -> Dict[str, Any]:
    """
    Collects a complete, validated hardware and OS diagnostic snapshot of the Windows laptop.
    Returns a dictionary conforming to the Genesis Shadow Telemetry schema.
    """
    cpu_percent = get_cpu_usage(sample_duration=0.1)
    logical_cores = os.cpu_count() or 4
    processor_name = platform.processor() or "x86_64 Family Processor"

    return {
        "device_id": device_id,
        "system": get_system_info(),
        "cpu": {
            "percent_usage": cpu_percent,
            "logical_cores": logical_cores,
            "physical_cores": max(1, logical_cores // 2),
            "model": processor_name[:140],
        },
        "memory": get_memory_info(),
        "disk": get_disk_info("C:"),
        "battery": get_battery_info(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


if __name__ == "__main__":
    import json
    snapshot = collect_system_snapshot()
    print(json.dumps(snapshot, indent=2))
