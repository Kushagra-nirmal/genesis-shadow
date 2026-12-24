# Genesis Shadow - Architecture & Security Blueprint

Welcome to the architectural design document for **Genesis Shadow**, a personal AI assistant built to coordinate your Android mobile device and Windows workstation.

---

## 1. Core Principle: Zero Unapproved Device-Changing Actions

Every operation executed across your devices falls into one of two clear tiers:

1. **Read-Only Inquiries (Safe)**
   - Examples: Checking laptop battery level, retrieving screen brightness setting, querying calendar events, or checking available disk space.
   - These actions cannot alter device state, delete data, or install software.

2. **State-Changing Actions (Restricted)**
   - Examples: Sending a message, creating or deleting a file, changing system settings, running an external script, modifying device configurations.
   - **Mandatory Approval Rule**: The AI assistant is architecturally forbidden from executing any state-changing action autonomously. It must create a pending proposal that waits for your explicit approval before execution.

---

## 2. High-Level System Architecture

```text
+-----------------------+                         +------------------------+
|      Android App      |                         |     Windows Agent      |
|   (Companion Client)  |                         | (Local System Service) |
+-----------+-----------+                         +-----------+------------+
            ^                                                 ^
            |         Authenticated Local Channels            |
            |            (WebSocket / REST API)               |
            v                                                 v
    +-----------------------------------------------------------------+
    |                     Central Backend (FastAPI)                   |
    |                                                                 |
    |  +--------------------+                     +----------------+  |
    |  |  Approval Gateway  | <=================> | State Machine  |  |
    |  |  (Human-in-the-Loop|                     | Pending/Denied |  |
    |  +---------+----------+                     +-------+--------+  |
    |            |                                        |           |
    |  +---------v----------+                     +-------v--------+  |
    |  |  Audit Log Store   |                     | Policy Engine  |  |
    |  |  (SQLite / Local)  |                     | (Role & Action)|  |
    |  +--------------------+                     +----------------+  |
    +--------------------------------+--------------------------------+
                                     ^
                                     | Structured Function Calls
                                     v
                    +---------------------------------+
                    |         Local-First AI          |
                    | (Ollama / Local LLM / Fallback) |
                    +---------------------------------+
```

---

## 3. Subsystem Breakdown

### A. Central FastAPI Backend
- **Role**: Coordinates device communication, sequences actions, and hosts the Approval Gateway.
- **Network Boundaries**: Binds exclusively to localhost loopback (`127.0.0.1`) during development. No ports are exposed to public networks.
- **Security**: Local mutual authentication tokens protect API routes against unauthorized local process access.

### B. The Approval Gateway
- **Action Staging Lifecycle**:
  1. AI analyzes a user request and determines that a device-changing action is required.
  2. Rather than executing the command, the AI generates a structured **Action Proposal**:
     - `action_id`: Unique identifier (UUID).
     - `target_device`: `WINDOWS` or `ANDROID`.
     - `action_type`: e.g., `create_file`, `launch_app`, `list_selected_folder`, `get_system_status`.
     - `parameters`: Canonical parameters (file path, text, destination).
     - `risk_assessment`: Human-readable summary of what will change.
     - `action_binding_hash`: SHA-256 deterministic cryptographic fingerprint.
  3. The Proposal enters the `PENDING` queue.
  4. An interactive approval prompt is presented to the user.
  5. If user selects **Approve**, the proposal enters `APPROVED` status (this authorizes execution, but does NOT execute).
  6. If user selects **Reject** (or if it times out), status becomes `DENIED` or `EXPIRED`.
- **Immutable Audit Log**: Every proposal, decision, and expiration is logged locally to an append-only table (`approval_audits`) protected by database triggers.

### C. Windows Agent
- **Role**: Lightweight native Windows service running in user-space.
- **Privilege Separation**: Operates strictly under standard user privileges. It does **not** run as Administrator or SYSTEM.
- **Execution Guard**: Rejects any execution instruction that does not contain a valid cryptographic signature issued by the Approval Gateway.

### D. Android Companion App
- **Role**: Portable command and approval interface.
- **Capabilities**: Instant notifications, one-tap approvals, and telemetry.

### E. Local-First AI Engine
- **Privacy First**: Natural language reasoning runs locally using `llama3.2:1b` over loopback `127.0.0.1:11434`.
- **Strict Function Schemas**: The model operates strictly through structured schemas with `extra="forbid"`. It cannot invoke raw shell commands or arbitrary network sockets.

---

## 4. Task Intelligence Engine Architecture

The Task Intelligence Engine converts natural-language user goals into structured, trackable, and verifiable task plans.

### Core Architectural Invariants

1. **Separation of Concerns (Governance vs. Workflow Execution)**:
   - `ApprovalProposal.status` (`PENDING`, `APPROVED`, `DENIED`, `EXPIRED`) strictly tracks **human authorization**.
   - `TaskPlan.status` (`DRAFT`, `NEEDS_CLARIFICATION`, `PENDING_APPROVAL`, `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED`) tracks **overall plan lifecycle**.
   - `SubTask.status` (`PENDING`, `WAITING_APPROVAL`, `READY`, `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED`, `SKIPPED`) tracks **individual subtask execution state**.
   - **Crucial Rule**: Human approval transitions a subtask from `WAITING_APPROVAL` to `READY`. Approval **never** marks a subtask as `COMPLETED`. Completion requires actual execution and verification.

2. **Execution Guard (HTTP 501 Protected)**:
   - In accordance with development boundaries, `POST /actions/execute/{approval_id}` remains strictly protected with `HTTP 501 Not Implemented`.
   - No subtask can transition to `COMPLETED` via execution until execution adapters are explicitly authorized and implemented.

3. **Filesystem & Action Security**:
   - `create_file`: Restricted strictly to the configured workspace root (`GENESIS_WORKSPACE_DIR`). Directory traversal (`..`) and executable extensions (`.exe`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.sh`, etc.) are prohibited.
   - `list_selected_folder`: Restricted strictly to explicitly authorized directories within the workspace or declared safe directory roots (`GENESIS_AUTHORIZED_FOLDERS`). Path traversal is prohibited.
   - `launch_app`: Restricted strictly to safe alphanumeric identifiers. Shell interpreters (`powershell`, `cmd`, `bash`, `python`, etc.) are blocked.

4. **History Preservation & Non-Destructive Operations**:
   - Subtasks reference approval proposals with `ondelete="SET NULL"`.
   - Task deletion is prohibited in favor of cancellation (`POST /tasks/plans/{id}/cancel`).
   - Audit logs in `approval_audits` are immutable and protected by SQLite triggers.
   - Production database (`genesis.db`) is preserved without data loss or dropping tables.

---

## 5. Development Milestones

| Phase | Milestone | Description |
| :--- | :--- | :--- |
| **Phase 1** | **Approval Gateway Foundation** | SQLite audit log, device registry, proposal state machine, execution guard. |
| **Phase 2** | **Personal Intelligence & Local LLM** | Ollama loopback integration (`llama3.2:1b`), opt-in persistent memory, telemetry diagnostics. |
| **Phase 3** | **Task Intelligence Engine (Current)** | Structured task planning, DAG cycle detection, multi-tier status state machines, proposal staging. |
| **Phase 4** | **Windows Agent Execution Integration** | Sandboxed action executor for approved proposals, active telemetry streaming. |
| **Phase 5** | **Android Companion Interface** | Mobile approval gateway, secure local pairing, push notifications. |
