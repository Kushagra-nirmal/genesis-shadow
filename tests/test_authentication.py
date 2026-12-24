"""
Automated Security Tests for Phase 4.1: Local API Authentication.

Verifies:
1. Missing bearer token returns HTTP 401 Unauthorized.
2. Invalid bearer token returns HTTP 401 Unauthorized.
3. Valid bearer token succeeds.
4. Public health endpoint (GET /) is accessible without token.
5. Failed authentication attempts record immutable API_AUTHENTICATION_FAILED audit records.
6. Audit records NEVER leak provided token values or credentials.
7. Config fails closed on missing or weak (< 32 char) tokens.
"""

import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base, get_db
from main import app
import config
from models import ApprovalAudit


@pytest.fixture
def auth_test_db(tmp_path):
    """Provides an isolated database for authentication audit log verification."""
    db_file = tmp_path / "auth_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal, engine
    app.dependency_overrides.pop(get_db, None)


def test_public_health_endpoint_allows_unauthenticated(auth_test_db):
    """Verifies that GET / is public and accessible without authentication."""
    client = TestClient(app)
    # Using X-Unauthenticated header tells conftest to omit the Authorization header
    resp = client.get("/", headers={"X-Unauthenticated": "1"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"


def test_protected_endpoint_rejects_missing_token(auth_test_db):
    """Verifies that accessing protected endpoints without a token returns 401."""
    SessionLocal, _ = auth_test_db
    client = TestClient(app)

    # Omitting Authorization header
    resp = client.get("/devices", headers={"X-Unauthenticated": "1"})
    assert resp.status_code == 401
    assert "Missing API bearer token" in resp.json()["detail"]
    assert resp.headers.get("www-authenticate") == "Bearer"

    # Verify audit log recorded failure
    with SessionLocal() as db:
        audits = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "API_AUTHENTICATION_FAILED").all()
        assert len(audits) >= 1
        latest = audits[-1]
        assert latest.details.get("reason") == "Missing API bearer token"
        assert latest.details.get("path") == "/devices"


def test_protected_endpoint_rejects_invalid_token(auth_test_db):
    """Verifies that accessing protected endpoints with an invalid token returns 401."""
    SessionLocal, _ = auth_test_db
    client = TestClient(app)

    bogus_token = "totally-invalid-and-malicious-token-1234567890"
    resp = client.get("/devices", headers={"Authorization": f"Bearer {bogus_token}"})
    assert resp.status_code == 401
    assert "Invalid API bearer token" in resp.json()["detail"]

    # Verify audit log recorded failure without leaking the bogus token
    with SessionLocal() as db:
        audits = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "API_AUTHENTICATION_FAILED").all()
        assert len(audits) >= 1
        latest = audits[-1]
        assert latest.details.get("reason") == "Invalid API bearer token"
        # SECURITY MANDATE: Plaintext invalid token must never appear in audit details
        assert bogus_token not in latest.details_json
        assert bogus_token not in str(latest.details)


def test_protected_endpoint_accepts_valid_token(auth_test_db):
    """Verifies that accessing protected endpoints with the valid token succeeds."""
    client = TestClient(app)
    valid_token = os.environ["GENESIS_API_TOKEN"]

    resp = client.get("/devices", headers={"Authorization": f"Bearer {valid_token}"})
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_config_fails_closed_on_missing_or_weak_token(monkeypatch):
    """Verifies that config.get_api_token() strictly fails closed on missing or weak tokens."""
    # Test missing token
    monkeypatch.delenv("GENESIS_API_TOKEN", raising=False)
    with pytest.raises(ValueError, match="not configured"):
        config.get_api_token()

    # Test empty token
    monkeypatch.setenv("GENESIS_API_TOKEN", "   ")
    with pytest.raises(ValueError, match="not configured"):
        config.get_api_token()

    # Test short/weak token (< 32 characters)
    monkeypatch.setenv("GENESIS_API_TOKEN", "short-token-123")
    with pytest.raises(ValueError, match="is insecure: length is 15 characters"):
        config.get_api_token()

    # Test valid token (>= 32 characters)
    secure_token = "a" * 32
    monkeypatch.setenv("GENESIS_API_TOKEN", secure_token)
    assert config.get_api_token() == secure_token


def test_server_fails_closed_when_token_unconfigured(monkeypatch, auth_test_db):
    """Verifies that server returns HTTP 500 if the server environment token is invalid."""
    client = TestClient(app)
    # Set a weak token in environment
    monkeypatch.setenv("GENESIS_API_TOKEN", "short")

    resp = client.get("/devices", headers={"Authorization": "Bearer some-token"})
    assert resp.status_code == 500
    assert "Server API authentication is not configured securely" in resp.json()["detail"]
