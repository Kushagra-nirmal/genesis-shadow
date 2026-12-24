"""
Windows Telemetry Agent for Genesis Shadow.

Coordinates between the Windows laptop host and the Genesis Shadow Central Gateway:
- Collects read-only diagnostic system snapshots.
- Sends validated snapshots over authenticated local loopback to the backend.
- Requests and displays the AI explanation of system health and performance.
"""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import sys
import time
from typing import Optional
import urllib.error
import urllib.parse
import urllib.request

# Ensure we can import telemetry_collector and credential_store locally
AGENT_DIR = Path(__file__).resolve().parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from telemetry_collector import collect_system_snapshot
from credential_store import get_agent_token, store_agent_token, migrate_legacy_config

CONFIG_FILE = AGENT_DIR / "agent_config.json"


def validate_server_url(url: str) -> str:
    """
    Validates that the server URL communicates exclusively with a numeric local loopback IP.
    
    Security Controls:
    - Accepts numeric loopback IPs (127.0.0.1 or ::1).
    - Rejects hostname 'localhost' and all other domain names (DNS rebinding prevention).
    - Rejects wildcard addresses (0.0.0.0, ::).
    - Rejects LAN/WAN IP addresses.
    - Rejects URLs with embedded credentials (user:pass).
    - Requires http or https scheme.
    - Validates port is between 1 and 65535.
    """
    if not url or not isinstance(url, str):
        raise ValueError("Server URL must be a non-empty string")

    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Invalid URL scheme '{parsed.scheme}'. Only http and https are permitted.")

    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in server URL are strictly prohibited.")

    hostname = (parsed.hostname or "").strip()
    if not hostname:
        raise ValueError("Server URL missing valid hostname")

    # Reject hostnames like 'localhost', 'evil.com', etc. - must be numeric IP
    ip_candidate = hostname.strip("[]")
    try:
        ip = ipaddress.ip_address(ip_candidate)
    except ValueError:
        raise ValueError(
            f"Host '{hostname}' rejected: Only numeric loopback IP addresses (127.0.0.1 or ::1) are allowed. "
            "Hostnames (including 'localhost') are prohibited to eliminate DNS rebinding vectors."
        )

    if not ip.is_loopback:
        raise ValueError(
            f"IP address '{hostname}' is not a local loopback interface. "
            "Connecting to external, LAN, or remote addresses is strictly prohibited."
        )

    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80

    if not (1 <= port <= 65535):
        raise ValueError(f"Port {port} is out of valid range (1-65535)")

    host_str = f"[{ip_candidate}]" if ip.version == 6 else ip_candidate
    return f"{parsed.scheme}://{host_str}:{port}"


def load_config() -> dict:
    """Loads cached device credentials and settings."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_config(cfg: dict) -> None:
    """
    Persists non-sensitive device configuration locally.
    SECURITY: Plaintext API tokens and secrets are strictly excluded from JSON storage.
    """
    clean_cfg = {k: v for k, v in cfg.items() if k != "api_token"}
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(clean_cfg, f, indent=2)


def get_auth_headers(token: Optional[str] = None) -> dict:
    """
    Constructs authorization headers using the secure resolution hierarchy:
    explicit parameter -> GENESIS_API_TOKEN environment variable -> Windows Credential Manager.
    Fails closed if no valid token is available.
    """
    resolved_token = token or get_agent_token()
    if not resolved_token:
        raise RuntimeError(
            "Authentication failed: No valid API bearer token found. "
            "Provide --token on startup or set GENESIS_API_TOKEN in the environment."
        )
    return {"Authorization": f"Bearer {resolved_token.strip()}"}


def register_with_gateway(server_url: str, device_name: str = "Windows Laptop", token: Optional[str] = None) -> str:
    """Registers this Windows device with the Central Gateway."""
    valid_server = validate_server_url(server_url)
    url = f"{valid_server.rstrip('/')}/devices"
    payload = json.dumps({
        "name": device_name,
        "device_type": "windows"
    }).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    headers.update(get_auth_headers(token))

    req = urllib.request.Request(
        url,
        data=payload,
        headers=headers
    )
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        device_id = data["device_id"]
        cfg = load_config()
        cfg["device_id"] = device_id
        cfg["device_name"] = device_name
        cfg["server_url"] = valid_server
        if token:
            # Store in Windows Credential Manager, NEVER in agent_config.json
            store_agent_token(token)
        save_config(cfg)
        return device_id


def ensure_device_id(server_url: str, token: Optional[str] = None) -> str:
    """Retrieves or provisions the registered device_id."""
    cfg = load_config()
    cached_id = cfg.get("device_id")
    if cached_id:
        return cached_id
    valid_server = validate_server_url(server_url)
    print(f"[*] No local device ID found. Registering with gateway at {valid_server}...")
    dev_id = register_with_gateway(valid_server, token=token)
    print(f"[+] Successfully registered device. ID: {dev_id}")
    return dev_id


def send_telemetry_snapshot(server_url: str, device_id: str, token: Optional[str] = None) -> dict:
    """Collects system snapshot and POSTs to Genesis Shadow backend."""
    valid_server = validate_server_url(server_url)
    snapshot = collect_system_snapshot(device_id=device_id)
    url = f"{valid_server.rstrip('/')}/devices/{device_id}/telemetry"

    headers = {"Content-Type": "application/json"}
    headers.update(get_auth_headers(token))

    req = urllib.request.Request(
        url,
        data=json.dumps(snapshot).encode("utf-8"),
        headers=headers
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_ai_explanation(server_url: str, device_id: str, token: Optional[str] = None) -> dict:
    """Requests the AI explanation of the laptop status from the backend."""
    valid_server = validate_server_url(server_url)
    url = f"{valid_server.rstrip('/')}/devices/{device_id}/telemetry/explain"
    headers = {"Accept": "application/json"}
    headers.update(get_auth_headers(token))

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def print_ai_explanation(exp: dict) -> None:
    """Renders the AI explanation cleanly to the terminal."""
    rating = exp.get("health_rating", "UNKNOWN")
    symbol = {
        "OPTIMAL": "[OK]",
        "GOOD": "[GOOD]",
        "ATTENTION_NEEDED": "[WARN]",
        "CRITICAL": "[CRITICAL]"
    }.get(rating, "[INFO]")

    print("\n" + "=" * 65)
    print(f"  GENESIS SHADOW — AI SYSTEM DIAGNOSTIC REPORT ({symbol} {rating})")
    print("=" * 65)
    print(f"\nDevice: {exp.get('device_name')} ({exp.get('device_id')})")
    print(f"Timestamp: {exp.get('timestamp')}")
    print("\n--- Executive Summary ---")
    print(exp.get("summary"))

    findings = exp.get("key_findings", [])
    if findings:
        print("\n--- Key Observations ---")
        for finding in findings:
            print(f" • {finding}")

    if exp.get("battery_analysis"):
        print("\n--- Battery Analysis ---")
        print(f" {exp.get('battery_analysis')}")

    print("\n--- Performance & Memory ---")
    print(f" {exp.get('performance_analysis')}")

    print("\n--- Storage ---")
    print(f" {exp.get('storage_analysis')}")

    recs = exp.get("recommendations", [])
    if recs:
        print("\n--- Recommended Actions ---")
        for rec in recs:
            print(f" -> {rec}")
    print("=" * 65 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Genesis Shadow — Windows Telemetry Agent")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="Genesis Shadow backend base URL")
    parser.add_argument("--token", default=None, help="Genesis Shadow API bearer token")
    parser.add_argument("--snapshot", action="store_true", help="Print local diagnostic snapshot to stdout and exit")
    parser.add_argument("--send", action="store_true", help="Capture snapshot and submit to backend")
    parser.add_argument("--explain", action="store_true", help="Submit snapshot and retrieve AI explanation")
    parser.add_argument("--daemon", action="store_true", help="Run periodically in daemon mode")
    parser.add_argument("--interval", type=int, default=30, help="Daemon interval in seconds (default: 30)")
    args = parser.parse_args()

    # Validate server URL strictly against network boundary rules
    try:
        validated_server = validate_server_url(args.server)
    except ValueError as val_err:
        print(f"[!] Invalid server URL: {val_err}")
        sys.exit(1)

    # Safely migrate any legacy plaintext token from agent_config.json
    try:
        migrate_legacy_config(CONFIG_FILE)
    except Exception as mig_err:
        print(f"[!] Security Migration Notice: {mig_err}")

    # If an explicit token argument was provided, persist to Windows Credential Manager
    if args.token:
        try:
            store_agent_token(args.token)
        except Exception as store_err:
            print(f"[!] Failed to store bearer token securely: {store_err}")
            sys.exit(1)

    if args.snapshot:
        snap = collect_system_snapshot()
        print(json.dumps(snap, indent=2))
        return

    # Fail-closed authentication pre-check for network operations
    try:
        get_auth_headers(args.token)
    except RuntimeError as auth_err:
        print(f"[!] {auth_err}")
        sys.exit(1)

    try:
        device_id = ensure_device_id(validated_server, token=args.token)
    except urllib.error.HTTPError as e:
        print(f"[!] Backend authentication failed (HTTP {e.code}): Check that your GENESIS_API_TOKEN is valid.")
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"[!] Could not connect to Genesis Shadow backend at {validated_server}: {e}")
        print("[!] Ensure the backend server is running: uvicorn main:app --host 127.0.0.1 --port 8000")
        sys.exit(1)

    if args.explain:
        print("[*] Collecting live system telemetry...")
        send_telemetry_snapshot(validated_server, device_id, token=args.token)
        print("[*] Requesting AI diagnostic analysis...")
        exp = get_ai_explanation(validated_server, device_id, token=args.token)
        print_ai_explanation(exp)
        return

    if args.send:
        print("[*] Collecting and submitting system snapshot...")
        resp = send_telemetry_snapshot(validated_server, device_id, token=args.token)
        print(f"[+] Snapshot stored successfully! Snapshot ID: {resp.get('id')}")
        return

    if args.daemon:
        print(f"[*] Starting Windows Telemetry daemon (reporting every {args.interval}s)...")
        print("[*] Press Ctrl+C to stop.")
        while True:
            try:
                resp = send_telemetry_snapshot(validated_server, device_id, token=args.token)
                print(f"[{time.strftime('%X')}] Snapshot sent: CPU {resp.get('cpu_percent')}% | RAM {resp.get('memory_percent')}% | Battery {resp.get('battery_percent')}%")
            except Exception as e:
                print(f"[!] Failed to send snapshot: {e}")
            time.sleep(args.interval)

    # Default action if no flags provided:
    snap = collect_system_snapshot(device_id)
    print(json.dumps(snap, indent=2))


if __name__ == "__main__":
    main()
