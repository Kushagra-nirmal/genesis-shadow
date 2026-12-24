"""
Automated Security Tests for Phase 4.1: Agent Network Security & URL Boundary Validation.

Verifies:
1. Windows agent URL validator accepts numeric loopback IPs (127.0.0.1, [::1]).
2. Windows agent URL validator strictly rejects hostnames (including 'localhost') to prevent DNS rebinding.
3. Windows agent URL validator strictly rejects wildcards (0.0.0.0, [::]).
4. Windows agent URL validator strictly rejects LAN/WAN/Public IPs.
5. Windows agent URL validator strictly rejects embedded credentials.
6. Windows agent URL validator strictly rejects non-http schemes.
7. Windows agent attaches Authorization headers when token is provided.
8. Backend config validator enforces numeric loopback interface binding.
"""

from pathlib import Path
import sys
import pytest

# Ensure windows-agent is importable
AGENT_DIR = Path(__file__).resolve().parent.parent / "windows-agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import agent
import config


def test_agent_url_accepts_numeric_loopback_ipv4():
    """Verifies that numeric IPv4 loopback (127.0.0.1) is accepted."""
    result = agent.validate_server_url("http://127.0.0.1:8000")
    assert result == "http://127.0.0.1:8000"

    result_default_port = agent.validate_server_url("http://127.0.0.1")
    assert result_default_port == "http://127.0.0.1:80"


def test_agent_url_accepts_numeric_loopback_ipv6():
    """Verifies that numeric IPv6 loopback ([::1]) is accepted."""
    result = agent.validate_server_url("http://[::1]:8000")
    assert result == "http://[::1]:8000"


def test_agent_url_rejects_localhost_dns_rebinding():
    """Verifies that 'localhost' is rejected to eliminate DNS rebinding attacks."""
    with pytest.raises(ValueError, match="Only numeric loopback IP addresses"):
        agent.validate_server_url("http://localhost:8000")


def test_agent_url_rejects_wildcard_addresses():
    """Verifies that wildcard addresses (0.0.0.0, [::]) are rejected."""
    with pytest.raises(ValueError, match="not a local loopback interface"):
        agent.validate_server_url("http://0.0.0.0:8000")

    with pytest.raises(ValueError, match="not a local loopback interface"):
        agent.validate_server_url("http://[::]:8000")


def test_agent_url_rejects_lan_and_wan_ips():
    """Verifies that LAN and public IP addresses are rejected."""
    # LAN IP
    with pytest.raises(ValueError, match="not a local loopback interface"):
        agent.validate_server_url("http://192.168.1.100:8000")

    # WAN/Public IP
    with pytest.raises(ValueError, match="not a local loopback interface"):
        agent.validate_server_url("http://8.8.8.8:8000")


def test_agent_url_rejects_arbitrary_domains():
    """Verifies that arbitrary external domain names are rejected."""
    with pytest.raises(ValueError, match="Only numeric loopback IP addresses"):
        agent.validate_server_url("http://evil.com:8000")


def test_agent_url_rejects_embedded_credentials():
    """Verifies that URLs with embedded usernames or passwords are rejected."""
    with pytest.raises(ValueError, match="Embedded credentials in server URL are strictly prohibited"):
        agent.validate_server_url("http://admin:secret@127.0.0.1:8000")


def test_agent_url_rejects_invalid_schemes():
    """Verifies that non-http/https schemes are rejected."""
    with pytest.raises(ValueError, match="Invalid URL scheme 'ftp'"):
        agent.validate_server_url("ftp://127.0.0.1:8000")

    with pytest.raises(ValueError, match="Invalid URL scheme 'file'"):
        agent.validate_server_url("file://127.0.0.1/path")


def test_agent_auth_headers_construction(monkeypatch):
    """Verifies that get_auth_headers attaches Authorization header correctly or fails closed."""
    # When token is explicitly provided
    headers = agent.get_auth_headers(token="explicit-token-12345-at-least-32-chars!!")
    assert headers.get("Authorization") == "Bearer explicit-token-12345-at-least-32-chars!!"

    # When valid token (>= 32 chars) is in environment
    monkeypatch.setenv("GENESIS_API_TOKEN", "env-token-67890-at-least-32-chars-long!!")
    headers = agent.get_auth_headers()
    assert headers.get("Authorization") == "Bearer env-token-67890-at-least-32-chars-long!!"

    # When no token is configured: fails closed
    monkeypatch.delenv("GENESIS_API_TOKEN", raising=False)
    monkeypatch.setattr(agent, "get_agent_token", lambda: None)
    with pytest.raises(RuntimeError, match="No valid API bearer token found"):
        agent.get_auth_headers()


def test_backend_config_loopback_validation():
    """Verifies that config.validate_loopback_host enforces strict numeric loopback IP."""
    assert config.validate_loopback_host("127.0.0.1") == "127.0.0.1"
    assert config.validate_loopback_host("::1") == "::1"
    assert config.validate_loopback_host("[::1]") == "[::1]"

    # Wildcards
    with pytest.raises(ValueError, match="Binding to wildcard address '0.0.0.0' is strictly prohibited"):
        config.validate_loopback_host("0.0.0.0")

    with pytest.raises(ValueError, match="Binding to wildcard address '::' is strictly prohibited"):
        config.validate_loopback_host("::")

    # Hostname localhost
    with pytest.raises(ValueError, match="numeric loopback IP required"):
        config.validate_loopback_host("localhost")

    # Remote IP
    with pytest.raises(ValueError, match="not a local loopback IP address"):
        config.validate_loopback_host("10.0.0.5")


def test_cors_loopback_origins_allowed_and_external_rejected():
    """
    Dedicated test for Phase 4.1 / 4.2 CORS boundaries:
    - Verifies loopback frontend origins (http://127.0.0.1:5173, http://localhost:5173) are allowed.
    - Verifies untrusted external origins (http://evil.com) are rejected by CORS headers.
    - Verifies both / and /health return 200 without authentication.
    """
    from starlette.testclient import TestClient
    from main import app

    client = TestClient(app)

    # 1. Test / and /health unauthenticated availability
    res_root = client.get("/")
    assert res_root.status_code == 200
    assert res_root.json()["status"] == "healthy"

    res_health = client.get("/health")
    assert res_health.status_code == 200
    assert res_health.json()["status"] == "healthy"

    # 2. Test allowed loopback origin: http://127.0.0.1:5173
    res_allowed_ip = client.get("/health", headers={"Origin": "http://127.0.0.1:5173"})
    assert res_allowed_ip.status_code == 200
    assert res_allowed_ip.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

    # 3. Test allowed loopback origin: http://localhost:5173
    res_allowed_host = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert res_allowed_host.status_code == 200
    assert res_allowed_host.headers.get("access-control-allow-origin") == "http://localhost:5173"

    # 4. Test disallowed external origin: http://evil.com
    res_disallowed = client.get("/health", headers={"Origin": "http://evil.com"})
    assert res_disallowed.status_code == 200
    assert "access-control-allow-origin" not in res_disallowed.headers
