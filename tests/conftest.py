"""
Pytest configuration and test isolation fixtures for Genesis Shadow.

Phase 4.1: Security Foundation & Device Trust.

Provides:
- Synthetic 32+ char test API token in environment.
- Transparent bearer token injection for Starlette TestClient unless explicitly opted out
  via 'X-Unauthenticated: 1' header or custom Authorization header.
- Preserves 100% backward compatibility for all existing integration test suites.
"""

import os
from pathlib import Path
import sys
import pytest
from starlette.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

SYNTHETIC_TEST_TOKEN = "synthetic-test-token-at-least-32-chars-long-sec41"

# Ensure environment variable is set before any modules import config
os.environ["GENESIS_API_TOKEN"] = SYNTHETIC_TEST_TOKEN
os.environ["GENESIS_HOST"] = "127.0.0.1"
os.environ["GENESIS_PORT"] = "8000"

# Wrap TestClient.request so that existing tests automatically send the valid token
_orig_request = TestClient.request


def _auth_aware_request(self, method, url, **kwargs):
    headers = kwargs.get("headers")
    if headers is None:
        headers = {}
    elif isinstance(headers, dict):
        headers = dict(headers)
    else:
        # In case headers is a list/tuple of pairs
        headers = dict(headers)

    # Check for explicit unauthenticated signal from negative security tests
    if "X-Unauthenticated" in headers:
        headers.pop("X-Unauthenticated", None)
    elif "Authorization" not in headers and "authorization" not in headers:
        token = os.environ.get("GENESIS_API_TOKEN", SYNTHETIC_TEST_TOKEN)
        headers["Authorization"] = f"Bearer {token}"

    kwargs["headers"] = headers
    return _orig_request(self, method, url, **kwargs)


TestClient.request = _auth_aware_request
