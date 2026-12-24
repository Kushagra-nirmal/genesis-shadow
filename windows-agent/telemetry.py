import os
import platform
import time
from datetime import datetime, timezone

import psutil


def get_system_snapshot():
    """Collect a read-only snapshot of Windows system metrics."""

    memory = psutil.virtual_memory()

    system_drive = os.environ.get("SystemDrive", "C:") + "\\"
    disk = psutil.disk_usage(system_drive)

    battery_info = psutil.sensors_battery()

    battery = None
    if battery_info is not None:
        battery = {
            "percent": battery_info.percent,
            "plugged_in": battery_info.power_plugged,
            "seconds_remaining": (
                battery_info.secsleft
                if battery_info.secsleft >= 0
                else None
            ),
        }

    boot_timestamp = psutil.boot_time()
    boot_time = datetime.fromtimestamp(
        boot_timestamp, tz=timezone.utc
    ).astimezone().isoformat()

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "system": {
            "platform": platform.system(),
            "version": platform.version(),
            "hostname": platform.node(),
            "boot_time": boot_time,
            "uptime_seconds": int(time.time() - boot_timestamp),
        },
        "cpu": {
            "usage_percent": psutil.cpu_percent(interval=0.5),
            "logical_cores": psutil.cpu_count(logical=True),
            "physical_cores": psutil.cpu_count(logical=False),
        },
        "memory": {
            "total_bytes": memory.total,
            "available_bytes": memory.available,
            "used_bytes": memory.used,
            "usage_percent": memory.percent,
        },
        "storage": {
            "drive": system_drive,
            "total_bytes": disk.total,
            "free_bytes": disk.free,
            "used_bytes": disk.used,
            "usage_percent": disk.percent,
        },
        "battery": battery,
    }
