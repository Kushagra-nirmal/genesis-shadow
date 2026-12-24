# Genesis Shadow — Phase 4.1: Security Foundation & Device Trust

**Document Version:** 1.0.0  
**Phase Status:** Fully Implemented and Verified  
**Date:** 2026-11-01  
**Project:** Genesis Shadow  
**Milestone:** Phase 4.1 Delivery Report  

---

## 1. Executive Summary

Phase 4.1 establishes the cryptographic, network, and database security foundations required before Genesis Shadow introduces multi-device connectivity, voice interactions, or controlled device operations. 

All six architectural security requirements mandated in the Phase 4.1 authorization have been designed, implemented, and verified:
1. **SQLite Foreign-Key Constraint Enforcement:** Globally active on every DBAPI connection via SQLAlchemy engine connect event hooks.
2. **Local API Authentication:** Secure `Authorization: Bearer <token>` required on all sensitive FastAPI endpoints with constant-time verification, audit logging on failure, and fail-closed validation for tokens shorter than 32 characters.
3. **Backend Network Boundary:** Validates that the backend binds strictly to numeric loopback IP interfaces (`127.0.0.1` or `::1`), rejecting wildcard addresses (`0.0.0.0`, `::`) and external LAN/WAN interfaces. Restrictive CORS middleware limits requests to loopback origins.
4. **Windows Agent URL Boundary & Network Defense:** Replaced naive hostname acceptance with strict numeric loopback parsing, eliminating DNS rebinding vectors (`localhost`, `evil.com`), blocking embedded URL credentials, and injecting bearer tokens into telemetry dispatches.
5. **Device Identity Architecture (Database Migration Version 3):** Additively extended `devices` table with `platform`, `identity_status`, `last_authenticated_at`, `credential_version`, and `credential_hash`. Created `consumed_approval_nonces` table with cascading foreign keys. `credential_hash` is strictly omitted from API responses (`DeviceResponse`).
6. **Signed Approval Architecture:** Implemented `backend/approval_signing.py` using HMAC-SHA256 bound cryptographically to `proposal_id`, `device_id`, `action_binding_hash`, `nonce`, and `expires_at`, with atomic one-time nonce consumption.
7. **Strict Safety Boundary:** `POST /actions/execute/{approval_id}` strictly preserved returning `HTTP 501 Not Implemented`.

---

## 2. Security Foundation Implementation Details

### 2.1 SQLite Foreign-Key Constraint Enforcement
- **Mechanism:** Implemented `enable_sqlite_foreign_keys(Engine)` in `backend/database.py` listening on the global SQLAlchemy `Engine` connect event.
- **Behavior:** Executes `PRAGMA foreign_keys = ON;` on every SQLite connection checked out from the pool or created dynamically.
- **Verification:** Verified via `tests/test_database_security.py` that orphan proposals or orphan nonces violate foreign key constraints and raise `sqlite3.IntegrityError`. Verified on the live production database (`PRAGMA foreign_key_check` returned 0 violations).

### 2.2 Local API Authentication & Audit Failure Tracking
- **Configuration (`backend/config.py`):** `get_api_token()` reads `GENESIS_API_TOKEN`. It enforces a minimum length of 32 characters and strictly fails closed (raises `ValueError`) if the token is unset, empty, or shorter than 32 characters. No default or fallback token is permitted.
- **Dependency (`backend/auth.py`):** `verify_api_token` extracts credentials using `HTTPBearer(auto_error=False)` and validates them against the configured token using `secrets.compare_digest` to prevent timing attacks.
- **Audit Logging:** Unauthenticated requests or invalid token submissions stage and commit an `API_AUTHENTICATION_FAILED` event in `approval_audits`. Under no circumstances is the supplied token or caller secret leaked in the audit logs or console output.
- **Protected Surface:** All routes except public root `GET /` (`/devices/*`, `/actions/*`, `/approvals/*`, `/audit/*`, `/conversations/*`, `/memories/*`, `/tasks/*`, `/telemetry/*`, `/context/*`, `/llm/status`) require valid bearer authentication.

### 2.3 Backend Network Boundary & CORS
- **Configuration Validator (`backend/config.py`):** `validate_loopback_host(host)` inspects the bound host using `ipaddress.ip_address`. It strictly rejects wildcards (`0.0.0.0`, `::`) and non-loopback addresses (`192.168.x.x`, public IPs).
- **Startup Enforcement:** In `backend/main.py` lifespan startup, `get_server_config()` verifies host and port parameters before the server serves traffic.
- **CORS Hardening:** `CORSMiddleware` explicitly allows only loopback origins (`http://127.0.0.1:8000`, `http://localhost:8000`). Wildcard origins (`allow_origins=["*"]`) are strictly disallowed.

### 2.4 Windows Agent URL Boundary Validation
- **URL Parser (`windows-agent/agent.py`):** `validate_server_url(url)` parses candidate URLs with `urllib.parse.urlsplit` and validates hostnames with `ipaddress.ip_address`.
- **DNS Rebinding Defense:** The agent rejects hostnames including `localhost` and domain names, requiring explicit numeric loopback IPs (`127.0.0.1` or `[::1]`).
- **Credential Stripping:** Embedded user/password credentials in URLs are blocked.
- **Token Dispatch:** The agent automatically appends `Authorization: Bearer <token>` to telemetry snapshot submissions, device registration, and AI diagnostic requests.

### 2.5 Device Identity Architecture & Migration Version 3
- **Schema Migration (`backend/migrations.py`):** Migration version 3 (`phase_4_1_security_foundation_device_trust`) was applied.
  - Added columns to `devices`:
    - `platform` (`VARCHAR(50) NOT NULL DEFAULT 'windows'`)
    - `identity_status` (`VARCHAR(30) NOT NULL DEFAULT 'REGISTERED'`)
    - `last_authenticated_at` (`DATETIME NULL`)
    - `credential_version` (`INTEGER NOT NULL DEFAULT 1`)
    - `credential_hash` (`VARCHAR(128) NULL`)
  - Backfilled existing devices to map `platform` to existing `device_type`.
  - Created `consumed_approval_nonces` table with primary key `nonce` and foreign keys referencing `approval_proposals(id)` and `devices(id)`.
- **Response Privacy:** `DeviceResponse` in `backend/schemas.py` serializes identity metadata while omitting `credential_hash`.

### 2.6 Signed Approval Architecture
- **Cryptographic Signing (`backend/approval_signing.py`):**
  - Canonical payload format: `proposal_id:device_id:action_binding_hash:nonce:expires_at_iso`
  - HMAC-SHA256 signature generation and constant-time verification (`secrets.compare_digest`).
  - `verify_and_consume_approval(db, ...)` conducts a 6-stage validation pipeline:
    1. Verifies approving device exists, is active, not revoked, and possesses configured credentials.
    2. Verifies proposal exists and matches the deterministic `action_binding_hash`.
    3. Verifies `expires_at` has not elapsed.
    4. Verifies `nonce` has not already been consumed (replay attack mitigation).
    5. Verifies cryptographic signature validity against `device.credential_hash`.
    6. Atomically commits consumed nonce to `consumed_approval_nonces`, updates `device.last_authenticated_at`, and stages an `APPROVAL_SIGNATURE_VERIFIED` audit event.

### 2.7 Disabled Execution Safety Boundary
- `POST /actions/execute/{approval_id}` continues to return `HTTP 501 Not Implemented`. No remote execution, shell execution, Android collection, or autonomous device actions are permitted in this phase.

---

## 3. Database State & Production Integrity Verification

Prior to any migration, a byte-for-byte backup was taken: `backend/genesis.db.pre_phase4_1_bak`.

Following the application of Migration Version 3 on `backend/genesis.db`:
- **Integrity Check:** `PRAGMA integrity_check` returned `ok`.
- **Foreign Key Check:** `PRAGMA foreign_key_check` returned `0` violations.
- **Audit Ledger Preservation:** Exactly `23` historical audit entries remain intact. No audit records were altered or deleted.
- **Schema Migrations Table:**
  - Version 2: `phase_3_1_advanced_memory_fts5`
  - Version 3: `phase_4_1_security_foundation_device_trust`

---

## 4. Test Suite Execution & Regression Results

A dedicated test suite of 28 new automated security tests was authored to cover every Phase 4.1 security control. The entire regression suite was executed via pytest:

| Test Module | Tests | Status | Scope |
|---|---|---|---|
| `tests/test_authentication.py` | 6 | **PASSED** | Missing/invalid token rejection, valid token acceptance, public health endpoint, audit log non-leakage, weak token rejection. |
| `tests/test_database_security.py` | 4 | **PASSED** | PRAGMA foreign_keys verification, orphan proposal rejection, orphan nonce rejection, audit append-only triggers. |
| `tests/test_agent_network_security.py` | 10 | **PASSED** | Numeric IPv4/IPv6 loopback acceptance, DNS rebinding rejection, wildcard rejection, LAN/WAN rejection, credential rejection, auth headers. |
| `tests/test_device_identity.py` | 2 | **PASSED** | Migration version 3 lifecycle, idempotency, backfill, rollback, DeviceResponse credential omission. |
| `tests/test_signed_approvals.py` | 6 | **PASSED** | HMAC signing/verification, nonce replay rejection, expiration rejection, binding mismatch rejection, revoked device rejection, HTTP 501 execution guard. |
| **Existing Phase 1–3 Regression Suite** | 155 | **PASSED** | Baseline task dispatch, memory lifecycle, FTS5 retrieval, context assembly, telemetry planning. |
| **Total Test Suite** | **183** | **100% PASSED** | **0 failures, 0 regressions** |

---

## 5. Summary of Modified & Added Files

- `backend/database.py`: Added global SQLite foreign key event listener and exported `enable_sqlite_foreign_keys`.
- `backend/config.py`: Centralized configuration, token length enforcement (fail-closed < 32 chars), and loopback host validation.
- `backend/.env.example`: Configuration template with secure random token requirements.
- `backend/auth.py`: Token authentication dependency with constant-time verification and non-leaking audit logging.
- `backend/main.py`: Enforced authentication dependency across all sensitive endpoints; added restrictive CORS middleware.
- `backend/models.py`: Added identity columns to `Device`; added `ConsumedApprovalNonce` model.
- `backend/schemas.py`: Updated `DeviceResponse` (omitting credential hash); added `SignedApprovalDecision`.
- `backend/migrations.py`: Added Migration Version 3 (`apply_phase_4_1_migration` and `rollback_phase_4_1_migration`).
- `backend/approval_signing.py`: Implemented HMAC-SHA256 signature generation, verification, and atomic nonce consumption.
- `windows-agent/agent.py`: Implemented numeric loopback URL validation, credential stripping, and bearer token header support.
- `tests/conftest.py`: Test environment token setup and transparent TestClient token injection.
- `tests/test_authentication.py`: Dedicated authentication security tests.
- `tests/test_database_security.py`: Foreign key and database immutability tests.
- `tests/test_agent_network_security.py`: Network boundary and URL validation tests.
- `tests/test_device_identity.py`: Device identity migration and schema tests.
- `tests/test_signed_approvals.py`: Cryptographic signing, replay defense, and execution guard tests.

---

## 6. Readiness for Phase 4.2

Genesis Shadow has established a verified security foundation:
- APIs are authenticated and guarded against timing attacks.
- Network boundaries prevent remote exposure and DNS rebinding.
- SQLite foreign key integrity is globally enforced.
- Approvals can be cryptographically signed, bound to device identity and action payload, and guarded against replay.
- Execution remains disabled until authorized.

Phase 4.1 is complete. Awaiting user authorization before proceeding to Phase 4.2.
