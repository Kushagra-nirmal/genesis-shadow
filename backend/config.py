"""
Centralized Configuration and Network Boundary Enforcement for Genesis Shadow.

Phase 4.1: Security Foundation & Device Trust.

Security Controls:
- Fails closed if GENESIS_API_TOKEN is missing or weak (< 32 characters).
- Prohibits fallback tokens in production.
- Validates that server host is bound strictly to local loopback interface (127.0.0.1 or ::1).
- Rejects wildcards (0.0.0.0, ::) and non-loopback addresses.
- Restricts CORS headers strictly to local loopback origins.
"""

import ipaddress
import os
from typing import List, Tuple
from urllib.parse import urlparse

MIN_TOKEN_LENGTH = 32
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"

ALLOWED_CORS_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]


def get_api_token() -> str:
    """
    Retrieves and validates the local API bearer token.
    Fails closed (raises ValueError) if missing, empty, or shorter than 32 characters.
    Never returns a hardcoded or default token.
    """
    token = os.getenv("GENESIS_API_TOKEN", "").strip()
    if not token:
        raise ValueError(
            "GENESIS_API_TOKEN is not configured. Genesis Shadow requires a cryptographically "
            "random bearer token of at least 32 characters. Set GENESIS_API_TOKEN in your environment."
        )
    if len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(
            f"GENESIS_API_TOKEN is insecure: length is {len(token)} characters. "
            f"A minimum of {MIN_TOKEN_LENGTH} characters is strictly required."
        )
    return token


def validate_loopback_host(host: str) -> str:
    """
    Validates that the host address is a strict numeric loopback IP address (127.0.0.1 or ::1).
    Rejects wildcards (0.0.0.0, ::), LAN/WAN addresses, and unverified hostnames.
    """
    clean_host = (host or "").strip()
    if not clean_host:
        raise ValueError("Server host cannot be empty")

    if clean_host in {"0.0.0.0", "::", "[::]"}:
        raise ValueError(
            f"Security boundary violation: Binding to wildcard address '{clean_host}' is strictly prohibited. "
            "Genesis Shadow must bind exclusively to the local loopback interface (127.0.0.1 or ::1)."
        )

    # Parse and test if it is a valid numeric loopback IP
    try:
        # Strip brackets if IPv6
        ip_str = clean_host.strip("[]")
        ip = ipaddress.ip_address(ip_str)
        if not ip.is_loopback:
            raise ValueError(
                f"Security boundary violation: Host '{clean_host}' is not a local loopback IP address. "
                "Remote, LAN, and public network bindings are strictly prohibited."
            )
        return clean_host
    except ValueError as e:
        if "Security boundary violation" in str(e):
            raise
        raise ValueError(
            f"Invalid host address '{clean_host}': numeric loopback IP required (127.0.0.1 or ::1). {e}"
        )


def validate_ollama_url(url: str = DEFAULT_OLLAMA_URL) -> str:
    """
    Validates that the Ollama LLM endpoint communicates exclusively over local loopback.
    """
    clean_url = (url or "").strip()
    if not clean_url:
        clean_url = DEFAULT_OLLAMA_URL

    parsed = urlparse(clean_url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Invalid Ollama URL scheme '{parsed.scheme}'. Only http is supported.")

    hostname = (parsed.hostname or "").strip().strip("[]")
    if not hostname:
        raise ValueError("Ollama URL must specify a valid host")

    if hostname == "localhost":
        # Accept localhost for local Ollama daemon resolution, but normalize
        return clean_url

    try:
        ip = ipaddress.ip_address(hostname)
        if not ip.is_loopback:
            raise ValueError(f"Ollama URL host '{hostname}' is not a local loopback IP address.")
    except ValueError as e:
        if "not a local loopback" in str(e):
            raise
        raise ValueError(f"Ollama URL host '{hostname}' must be a numeric loopback IP address or localhost.")

    return clean_url


def get_server_config() -> dict:
    """
    Returns validated server network configuration.
    """
    raw_host = os.getenv("GENESIS_HOST", DEFAULT_HOST)
    host = validate_loopback_host(raw_host)

    try:
        port = int(os.getenv("GENESIS_PORT", str(DEFAULT_PORT)))
        if not (1 <= port <= 65535):
            raise ValueError("Port must be between 1 and 65535")
    except ValueError as exc:
        raise ValueError(f"Invalid GENESIS_PORT configuration: {exc}")

    return {
        "host": host,
        "port": port,
        "cors_origins": ALLOWED_CORS_ORIGINS,
        "ollama_url": validate_ollama_url(os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL))
    }
