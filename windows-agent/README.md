# Genesis Shadow — Windows Telemetry Agent

The **Windows Telemetry Agent** is a lightweight, non-privileged diagnostic agent designed to collect safe hardware and OS diagnostics from your Windows laptop and report them securely to the Genesis Shadow Central Gateway.

---

## 🔒 Security Design

1. **Strict User-Space Execution**:
   - Runs with standard user privileges.
   - **No Administrator or SYSTEM elevation required**.
2. **Zero Unauthorized State Changes**:
   - This agent only performs safe, read-only system queries (battery status, RAM, CPU load, C: disk space, uptime).
   - It cannot modify registry keys, delete files, or execute unverified shell commands.
3. **Zero Third-Party Binary Dependencies**:
   - Implemented in native Python using Win32 C APIs (`GlobalMemoryStatusEx`, `GetSystemPowerStatus`, `GetSystemTimes`, `GetTickCount64`) via `ctypes`.
   - Requires no C++ compiler or binary wheel installation.
4. **Strict Schema Conformance**:
   - Every snapshot is validated by the Central Backend using Pydantic models with `extra='forbid'`, blocking model injection or arbitrary payload tampering.

---

## 📡 Telemetry Snapshot JSON Schema

```json
{
  "device_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "system": {
    "os_name": "Windows",
    "os_release": "11",
    "os_version": "10.0.26300",
    "hostname": "KUSHAGRA",
    "uptime_hours": 43.32
  },
  "cpu": {
    "percent_usage": 12.5,
    "logical_cores": 12,
    "physical_cores": 6,
    "model": "Intel64 Family 6 Model 186 Stepping 2, GenuineIntel"
  },
  "memory": {
    "total_gb": 15.67,
    "available_gb": 7.53,
    "used_gb": 8.14,
    "percent_used": 51.0
  },
  "disk": {
    "drive": "C:",
    "total_gb": 474.53,
    "free_gb": 356.85,
    "used_gb": 117.68,
    "percent_used": 24.8
  },
  "battery": {
    "percent": 64,
    "is_plugged_in": false,
    "status": "discharging"
  },
  "captured_at": "2026-10-30T05:30:03.695466+00:00"
}
```

---

## 🚀 Usage

### 1. Inspect Local Telemetry Directly (Offline)
Print the instantaneous snapshot formatted as JSON without communicating with the server:
```powershell
python agent.py --snapshot
```

### 2. Submit Snapshot to Genesis Shadow Backend
Automatically register the laptop (if not already cached in `agent_config.json`) and POST the snapshot to the backend:
```powershell
python agent.py --send --server http://127.0.0.1:8000
```

### 3. Ask AI to Explain Your Laptop Status
Submit telemetry and immediately receive a human-readable AI diagnostic report:
```powershell
python agent.py --explain --server http://127.0.0.1:8000
```

### 4. Continuous Background Monitoring
Run as a background daemon reporting telemetry on a periodic interval (e.g. every 60 seconds):
```powershell
python agent.py --daemon --interval 60 --server http://127.0.0.1:8000
```
