"""
Local API Authentication Dependency and Audit Logging for Genesis Shadow.

Phase 4.1: Security Foundation & Device Trust.

Security Controls:
- Requires cryptographically secure bearer token on protected endpoints.
- Validates token in constant time using secrets.compare_digest to prevent timing attacks.
- Fails closed if the server token is unconfigured or weak (< 32 characters).
- Records immutable audit events (API_AUTHENTICATION_FAILED) for unauthenticated or invalid attempts.
- Never logs invalid tokens, credentials, or private keys to audit logs or console.
"""

import logging
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from config import get_api_token
from database import get_db
from approval_service import stage_audit_event

logger = logging.getLogger("genesis.auth")
security = HTTPBearer(auto_error=False)


def _log_auth_failure(db: Session, request: Request, reason: str) -> None:
    """
    Stages and commits an immutable audit event for an authentication failure.
    Strictly excludes the invalid credential payload from the log.
    """
    try:
        client_host = request.client.host if request.client else "unknown"
        stage_audit_event(
            db=db,
            event_type="API_AUTHENTICATION_FAILED",
            actor="anonymous",
            approval_id=None,
            details={
                "reason": reason,
                "path": request.url.path,
                "method": request.method,
                "client_host": client_host
            }
        )
        db.commit()
    except Exception as exc:
        logger.error(f"Failed to record authentication failure audit event: {exc}")
        db.rollback()


def verify_api_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> str:
    """
    FastAPI dependency validating the Authorization: Bearer <token> header.
    Constant-time comparison prevents timing analysis.
    Fails closed if the token is missing, invalid, or server token is misconfigured.
    """
    # 1. Retrieve configured server token (fails closed if missing or < 32 chars)
    try:
        configured_token = get_api_token()
    except ValueError as exc:
        logger.critical(f"Server configuration error: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server API authentication is not configured securely"
        )

    # 2. Check presence of Authorization: Bearer credentials
    if not credentials or not credentials.credentials:
        _log_auth_failure(db, request, "Missing API bearer token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API bearer token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    provided_token = credentials.credentials.strip()

    # 3. Constant-time comparison
    if not secrets.compare_digest(provided_token, configured_token):
        _log_auth_failure(db, request, "Invalid API bearer token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API bearer token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    return provided_token
