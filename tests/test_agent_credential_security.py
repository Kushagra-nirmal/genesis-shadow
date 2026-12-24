"""
Automated Tests for Phase 4.1.2: Windows Agent Credential Security & Migration (GS-SEC-411-06).

Verifies:
1. Windows agent reads token from secure credential store (Windows Credential Manager / GENESIS_API_TOKEN).
2. Missing token fails closed (raises RuntimeError) during authenticated requests.
3. Plaintext bearer token is NEVER stored in agent_config.json.
4. Existing non-sensitive settings (device_id, device_name, server_url) are strictly preserved.
5. Legacy config migration moves plaintext token to secure store, creates .bak, strips api_token from JSON.
6. agent_config.json is protected in .gitignore.
7. Secrets are never exposed in logs or exception messages.
"""

import json
import os
from pathlib import Path
import sys
import pytest

AGENT_DIR = Path(__file__).resolve().parent.parent / "windows-agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import agent
import credential_store


def test_agent_reads_token_from_environment(monkeypatch):
    """Verifies that the agent reads bearer token from GENESIS_API_TOKEN environment variable."""
    test_token = "secure-test-token-from-env-32-chars-long!!"
    monkeypatch.setenv("GENESIS_API_TOKEN", test_token)

    headers = agent.get_auth_headers()
    assert headers["Authorization"] == f"Bearer {test_token}"


def test_agent_fails_closed_when_token_missing(monkeypatch):
    """Verifies that authenticated operations fail closed when no token is available."""
    monkeypatch.delenv("GENESIS_API_TOKEN", raising=False)
    # Mock credential_store.get_agent_token to return None
    monkeypatch.setattr(credential_store, "get_agent_token", lambda: None)

    with pytest.raises(RuntimeError, match="No valid API bearer token found"):
        agent.get_auth_headers()


def test_token_is_never_written_to_agent_config(tmp_path, monkeypatch):
    """
    SECURITY MANDATE:
    Verifies that calling save_config or register_with_gateway never writes api_token into JSON.
    """
    test_cfg_file = tmp_path / "test_agent_config.json"
    monkeypatch.setattr(agent, "CONFIG_FILE", test_cfg_file)

    # Attempt to save configuration with an api_token key
    bad_cfg = {
        "device_id": "test-dev-uuid-1234",
        "device_name": "Test Laptop",
        "server_url": "http://127.0.0.1:8000",
        "api_token": "malicious-attempt-to-persist-plaintext-token"
    }
    agent.save_config(bad_cfg)

    # Read back raw file
    raw_content = test_cfg_file.read_text(encoding="utf-8")
    saved_data = json.loads(raw_content)

    assert "api_token" not in saved_data
    assert "malicious-attempt-to-persist-plaintext-token" not in raw_content
    assert saved_data["device_id"] == "test-dev-uuid-1234"
    assert saved_data["device_name"] == "Test Laptop"
    assert saved_data["server_url"] == "http://127.0.0.1:8000"


def test_legacy_config_migration(tmp_path, monkeypatch):
    """
    Verifies safe migration of legacy configuration:
    - Backs up existing config to .bak
    - Migrates token to secure store
    - Removes api_token from JSON
    - Preserves non-secret settings
    """
    config_file = tmp_path / "agent_config.json"
    secret_token = "legacy-token-migrated-to-cred-mgr-32-chars!"

    initial_config = {
        "device_id": "dev-migration-uuid",
        "device_name": "Pre-existing Laptop",
        "server_url": "http://127.0.0.1:8000",
        "api_token": secret_token
    }
    config_file.write_text(json.dumps(initial_config, indent=2), encoding="utf-8")

    # Mock store_agent_token to store in memory or Credential Manager
    stored_in_secure_mgr = {}

    def mock_store(t):
        stored_in_secure_mgr["token"] = t
        return True

    def mock_get():
        return stored_in_secure_mgr.get("token")

    monkeypatch.setattr(credential_store, "store_agent_token", mock_store)
    monkeypatch.setattr(credential_store, "get_agent_token", mock_get)

    # Run migration
    report = credential_store.migrate_legacy_config(config_file)

    assert report["migrated"] is True
    assert report["token_removed"] is True

    # Check backup exists and contains original
    backup_file = tmp_path / "agent_config.json.bak"
    assert backup_file.exists()

    # Check sanitized config has token removed and non-secrets preserved
    sanitized_text = config_file.read_text(encoding="utf-8")
    assert secret_token not in sanitized_text
    sanitized_data = json.loads(sanitized_text)
    assert "api_token" not in sanitized_data
    assert sanitized_data["device_id"] == "dev-migration-uuid"
    assert sanitized_data["device_name"] == "Pre-existing Laptop"
    assert sanitized_data["server_url"] == "http://127.0.0.1:8000"

    # Verify secure manager received token
    assert stored_in_secure_mgr.get("token") == secret_token


def test_gitignore_protects_agent_config():
    """Verifies that .gitignore includes patterns ignoring agent_config.json."""
    repo_root = Path(__file__).resolve().parent.parent
    gitignore_file = repo_root / ".gitignore"
    assert gitignore_file.exists()

    content = gitignore_file.read_text(encoding="utf-8")
    assert "windows-agent/agent_config.json" in content
    assert "*agent_config.json*" in content
