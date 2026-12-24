"""
Cryptographic Signing and Verification Module for Genesis Shadow Approvals.

Phase 4.1: Signed Approval Architecture.

Security Controls:
- Binds approval signatures cryptographically to:
  1. proposal_id
  2. device_id (approving device)
  3. action_binding_hash (deterministic fingerprint of requested action & parameters)
  4. nonce (cryptographically random value strictly preventing replay attacks)
  5. expires_at (ISO timestamp bounding signature validity window)
- Enforces one-time nonce consumption via the `consumed_approval_nonces` table.
- Employs HMAC-SHA256 with constant-time verification (secrets.compare_digest).
- Strictly fails closed if credentials, timestamps, or bindings are invalid or expired.
- Note: Action execution remains disabled (HTTP 501 Not Implemented).
"""

from datetime import datetime, timezone
import hashlib
import hmac
import secrets
from typing import Any, Dict, Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from models import Device, ApprovalProposal, ConsumedApprovalNonce, utc_now
from approval_service import stage_audit_event


def canonicalize_approval_payload(
    proposal_id: str,
    device_id: str,
    action_binding_hash: str,
    nonce: str,
    expires_at: datetime
) -> str:
    """
    Constructs the deterministic canonical payload string for signing and verification.
    Format: proposal_id:device_id:action_binding_hash:nonce:expires_at_iso
    """
    # Ensure datetime has UTC timezone
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    else:
        expires_at = expires_at.astimezone(timezone.utc)

    iso_timestamp = expires_at.isoformat()
    return f"{proposal_id.strip()}:{device_id.strip()}:{action_binding_hash.strip().lower()}:{nonce.strip()}:{iso_timestamp}"


def generate_approval_signature(
    proposal_id: str,
    device_id: str,
    action_binding_hash: str,
    nonce: str,
    expires_at: datetime,
    secret: str
) -> str:
    """
    Generates an HMAC-SHA256 signature for the canonical approval payload.
    """
    if not secret:
        raise ValueError("Cannot sign approval with empty secret")
    canonical_payload = canonicalize_approval_payload(
        proposal_id, device_id, action_binding_hash, nonce, expires_at
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical_payload.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


def verify_approval_signature(
    signature: str,
    proposal_id: str,
    device_id: str,
    action_binding_hash: str,
    nonce: str,
    expires_at: datetime,
    secret: str
) -> bool:
    """
    Verifies an approval signature in constant time.
    """
    if not signature or not secret:
        return False
    expected = generate_approval_signature(
        proposal_id, device_id, action_binding_hash, nonce, expires_at, secret
    )
    return secrets.compare_digest(signature.strip().lower(), expected.lower())


def verify_and_consume_approval(
    db: Session,
    signature: str,
    proposal_id: str,
    device_id: str,
    action_binding_hash: str,
    nonce: str,
    expires_at: datetime
) -> Dict[str, Any]:
    """
    Performs comprehensive cryptographic verification and atomic nonce consumption.
    
    Verification pipeline:
    1. Look up approving device: check existence, active status, not revoked, and valid credential.
    2. Look up proposal: check existence and verify action_binding_hash matches proposal record.
    3. Expiration: ensure current UTC time has not exceeded expires_at.
    4. Nonce replay check: ensure nonce is not present in consumed_approval_nonces.
    5. Cryptographic signature: verify HMAC-SHA256 signature against device credential.
    6. Atomic consumption: insert consumed nonce, update device last_authenticated_at, stage audit record.
    """
    # 1. Device verification
    device = db.query(Device).filter(Device.id == device_id.strip()).first()
    if not device:
        return {"valid": False, "reason": "DEVICE_NOT_FOUND"}

    if not device.is_active or device.identity_status == "REVOKED":
        return {"valid": False, "reason": "DEVICE_NOT_ACTIVE"}

    if not device.credential_hash:
        return {"valid": False, "reason": "DEVICE_CREDENTIAL_NOT_CONFIGURED"}

    # 2. Proposal verification
    proposal = db.query(ApprovalProposal).filter(ApprovalProposal.id == proposal_id.strip()).first()
    if not proposal:
        return {"valid": False, "reason": "PROPOSAL_NOT_FOUND"}

    if proposal.action_binding_hash.lower() != action_binding_hash.strip().lower():
        return {"valid": False, "reason": "ACTION_BINDING_MISMATCH"}

    # 3. Expiration verification
    now = utc_now()
    exp_utc = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)
    if exp_utc <= now:
        return {"valid": False, "reason": "SIGNATURE_EXPIRED"}

    # 4. Nonce replay verification
    existing_nonce = db.query(ConsumedApprovalNonce).filter(
        ConsumedApprovalNonce.nonce == nonce.strip()
    ).first()
    if existing_nonce:
        return {"valid": False, "reason": "NONCE_ALREADY_CONSUMED"}

    # 5. Cryptographic signature check
    if not verify_approval_signature(
        signature=signature,
        proposal_id=proposal_id,
        device_id=device_id,
        action_binding_hash=action_binding_hash,
        nonce=nonce,
        expires_at=exp_utc,
        secret=device.credential_hash
    ):
        return {"valid": False, "reason": "INVALID_SIGNATURE"}

    # 6. Atomic nonce consumption & audit recording
    consumed = ConsumedApprovalNonce(
        nonce=nonce.strip(),
        proposal_id=proposal_id.strip(),
        device_id=device_id.strip(),
        consumed_at=now
    )
    db.add(consumed)

    device.last_authenticated_at = now

    stage_audit_event(
        db=db,
        event_type="APPROVAL_SIGNATURE_VERIFIED",
        actor=f"device:{device.id}",
        approval_id=proposal.id,
        details={
            "nonce": nonce.strip(),
            "expires_at": exp_utc.isoformat(),
            "action_binding_hash": action_binding_hash.strip().lower()
        }
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        err_msg = str(exc.orig if hasattr(exc, "orig") and exc.orig else exc).lower()
        # Inspect the actual constraint failure before mapping to NONCE_ALREADY_CONSUMED
        is_nonce_constraint = (
            "consumed_approval_nonces.nonce" in err_msg
            or ("unique" in err_msg and "nonce" in err_msg)
            or ("primary key" in err_msg and "consumed_approval_nonces" in err_msg)
        )
        if is_nonce_constraint:
            return {"valid": False, "reason": "NONCE_ALREADY_CONSUMED"}
        # Unrelated database integrity errors must propagate through normal error handling
        raise

    return {
        "valid": True,
        "nonce": nonce.strip(),
        "proposal_id": proposal_id.strip(),
        "device_id": device_id.strip(),
        "consumed_at": now.isoformat()
    }
