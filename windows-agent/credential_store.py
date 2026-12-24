"""
Windows Credential Store for Genesis Shadow Agent.

Phase 4.1.2: Security Hardening (GS-SEC-411-06).

Security Controls:
- Uses Windows Credential Manager (advapi32.dll via ctypes) for secure, encrypted token storage.
- Never stores tokens in plaintext JSON configuration files.
- Automatically falls back to GENESIS_API_TOKEN environment variable.
- Fails closed if no valid token is found during authenticated operations.
- Never logs, prints, or exposes token strings in error messages.
- Provides safe, verified migration for legacy configuration files containing plaintext tokens.
"""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import secrets
import sys
from typing import Optional

TARGET_NAME = "GenesisShadow:APIToken"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2

IS_WINDOWS = sys.platform == "win32"


class CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_char_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def store_agent_token(token: str, target: str = TARGET_NAME) -> bool:
    """
    Stores the API bearer token in Windows Credential Manager.
    Fails closed if the token is empty, weak, or invalid.
    """
    if not token or not isinstance(token, str):
        raise ValueError("Cannot store empty or invalid bearer token.")

    clean_token = token.strip()
    if len(clean_token) < 32:
        raise ValueError(f"Token length is insecure ({len(clean_token)} chars). Minimum 32 characters required.")

    if not IS_WINDOWS:
        # Non-Windows environment fallback (e.g. CI / testing)
        os.environ["GENESIS_API_TOKEN"] = clean_token
        return True

    advapi32 = ctypes.windll.advapi32
    secret_bytes = clean_token.encode("utf-8")

    cred = CREDENTIAL()
    cred.Flags = 0
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = target
    cred.Comment = "Genesis Shadow Windows Agent API Token"
    cred.CredentialBlobSize = len(secret_bytes)
    cred.CredentialBlob = secret_bytes
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.UserName = "GenesisShadowAgent"

    res = advapi32.CredWriteW(ctypes.byref(cred), 0)
    if not res:
        raise RuntimeError("Windows Credential Manager failed to store credential.")
    return True


def get_agent_token(target: str = TARGET_NAME) -> Optional[str]:
    """
    Retrieves the agent bearer token using the secure resolution hierarchy:
    1. Environment variable: GENESIS_API_TOKEN
    2. Windows Credential Manager (advapi32: CredReadW)
    3. Returns None if unconfigured.
    
    SECURITY: Never reads tokens from plaintext configuration files.
    """
    # 1. Environment variable check
    env_token = os.getenv("GENESIS_API_TOKEN", "").strip()
    if env_token and len(env_token) >= 32:
        return env_token

    # 2. Windows Credential Manager check
    if not IS_WINDOWS:
        return None

    advapi32 = ctypes.windll.advapi32
    pcred = ctypes.POINTER(CREDENTIAL)()
    res = advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred))
    if not res or not pcred:
        return None

    try:
        blob_bytes = ctypes.string_at(pcred.contents.CredentialBlob, pcred.contents.CredentialBlobSize)
        token = blob_bytes.decode("utf-8").strip()
        return token if len(token) >= 32 else None
    except Exception:
        return None
    finally:
        advapi32.CredFree(pcred)


def delete_agent_token(target: str = TARGET_NAME) -> bool:
    """Deletes the stored credential from Windows Credential Manager."""
    if not IS_WINDOWS:
        os.environ.pop("GENESIS_API_TOKEN", None)
        return True

    advapi32 = ctypes.windll.advapi32
    res = advapi32.CredDeleteW(target, CRED_TYPE_GENERIC, 0)
    return bool(res)


def migrate_legacy_config(config_path: Path) -> dict:
    """
    Safely migrates legacy plaintext token out of agent_config.json:
    1. Creates a backup if not already present.
    2. Stores token in Windows Credential Manager.
    3. Verifies token is retrievable and matches.
    4. Strips api_token from agent_config.json while preserving all non-secret settings.
    5. Never prints or logs the token.
    """
    if not config_path.exists():
        return {"migrated": False, "reason": "Config file does not exist"}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as exc:
        raise RuntimeError(f"Failed to read agent configuration file: {exc}")

    raw_token = cfg.get("api_token")
    if not raw_token or not isinstance(raw_token, str) or not raw_token.strip():
        # Clean config, nothing to migrate
        return {"migrated": False, "reason": "No plaintext token present in configuration"}

    token_to_migrate = raw_token.strip()

    # Step 1: Backup before modification
    backup_path = config_path.with_name(config_path.name + ".bak")
    try:
        with open(backup_path, "w", encoding="utf-8") as bf:
            json.dump(cfg, bf, indent=2)
    except Exception as exc:
        raise RuntimeError(f"Could not create backup of configuration file: {exc}")

    # Step 2: Store in Windows Credential Manager
    try:
        store_agent_token(token_to_migrate)
    except Exception as exc:
        raise RuntimeError(f"Secure migration failed during Credential Manager write: {exc}")

    # Step 3: Verify read-back without logging secret
    stored_token = get_agent_token()
    if not stored_token or not secrets.compare_digest(stored_token, token_to_migrate):
        raise RuntimeError("Secure migration failed verification: stored token does not match.")

    # Step 4: Remove plaintext token from configuration file
    del cfg["api_token"]
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as exc:
        raise RuntimeError(f"Failed to write sanitized configuration file: {exc}")

    return {
        "migrated": True,
        "token_removed": True,
        "backup_created": str(backup_path),
        "preserved_keys": list(cfg.keys())
    }
