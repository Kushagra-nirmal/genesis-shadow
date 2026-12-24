# Genesis Shadow — Central Backend & Approval Gateway

The Central Backend serves as the local coordination hub, conversational API, and human-in-the-loop **Approval Gateway** for Genesis Shadow. It enforces the system's core security principle: **no device-changing action can ever execute autonomously without explicit human approval**.

---

## 🔒 Security Architecture & Boundaries

> [!IMPORTANT]
> **Local Prototype Only**: This service is strictly a local development prototype.
> - **Loopback Binding**: Must bind exclusively to `127.0.0.1`. Never bind to `0.0.0.0` or expose this port to local networks or the internet.
> - **Registration vs. Authentication**: Device registration (`POST /devices`) assigns a local identifier for tracking. It **does not provide cryptographic authentication**. Do not treat registered devices as verified remote actors.
> - **Zero Direct Shell Execution**: The AI cannot pass raw shell commands to devices. All actions must conform to predefined schema definitions.
> - **Execution Disabled (HTTP 501)**: All calls to `POST /actions/execute/{approval_id}` return **HTTP 501 Not Implemented** across all states (`PENDING`, `APPROVED`, `DENIED`, `EXPIRED`). Execution engines remain disabled until authentication, device credentials, action-bound authorization signatures, replay protection, and execution-time checks are implemented in subsequent phases.
> - **Chat Storage Opt-in**: Conversational message history is ephemeral by default (`store_messages=False`). Messages are stored ONLY when the user explicitly opts into chat retention.
> - **Memories Saved ONLY on Explicit Request**: Long-term personal memories are never extracted or stored autonomously. Every memory creation requires explicit confirmation (`explicitly_approved=True`).
> - **Strict Field Validation (`extra='forbid'`)**: Any unexpected or injected fields (e.g. `status='APPROVED'`, `is_approved=True`, `admin=True`) are immediately rejected with `HTTP 400 Bad Request`.
> - **Cryptographic Action Binding**: Every proposal calculates a deterministic SHA-256 `action_binding_hash` over `(device_id, action_type, parameters)`. The proposal's action parameters are immutable after creation and verified at decision time.
> - **Genuinely Append-Only Audit**: The `approval_audits` table is protected against all `UPDATE` and `DELETE` operations using dual-layer enforcement: SQLite database triggers and SQLAlchemy ORM event listeners.
> - **Concurrency Safeguards**: Approval decisions use atomic conditional SQL updates to prevent race conditions during simultaneous requests.

---

## 🚀 Quickstart for Beginners

Follow these instructions using Windows PowerShell:

### 1. Prerequisites
Ensure Python is installed (Python 3.12 or compatible 3.13+):
```powershell
python --version
```

### 2. Set Up Virtual Environment
From the `GenesisShadow/backend` directory:
```powershell
cd C:\Users\01234\Downloads\Genesis\GenesisShadow\backend
python -m venv .venv
```

Activate the virtual environment:
```powershell
.\.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
Install all required packages (`FastAPI`, `Uvicorn`, `SQLAlchemy`, `Pydantic`, `pytest`, `httpx`):
```powershell
pip install -r requirements.txt
```

### 4. Run the Development Server
Launch the server bound strictly to loopback (`127.0.0.1`):
```powershell
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```
Once running, open your web browser to view the interactive OpenAPI documentation:
- **Swagger UI**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **ReDoc**: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

### 5. Run the Automated Tests
From the `GenesisShadow` root:
```powershell
cd C:\Users\01234\Downloads\Genesis\GenesisShadow
.\backend\.venv\Scripts\pytest -v tests/
```

---

## 📡 API Endpoints Specification

### Service & Device Registry
| Method | Endpoint | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Service health and version check | `200 OK` |
| `POST` | `/devices` | Register development device (`windows`, `android`) | `201 Created` |
| `GET` | `/devices` | List registered devices | `200 OK` |

### Approval Gateway
| Method | Endpoint | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/actions/propose` | Submit a structured action proposal | `201 Created` |
| `GET` | `/approvals` | List proposals with status (`PENDING`, `APPROVED`, `DENIED`, `EXPIRED`) | `200 OK` |
| `POST` | `/approvals/{id}/decide` | Record human decision (`approve` or `deny`) | `200 OK` |
| `POST` | `/actions/execute/{id}` | Attempt execution (disabled guard) | `501 Not Implemented` |
| `GET` | `/audit` | Inspect immutable local audit trail | `200 OK` |

### Conversational API (Chat Retention Opt-In)
| Method | Endpoint | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/conversations` | Create conversation session (storage defaults to off: `store_messages=False`) | `201 Created` |
| `GET` | `/conversations` | List conversation sessions | `200 OK` |
| `POST` | `/conversations/{id}/messages` | Send message (persisted ONLY if conversation opted into `store_messages=True`) | `200 OK` |
| `GET` | `/conversations/{id}/messages` | View chat message history (empty if opt-in was False) | `200 OK` |
| `DELETE` | `/conversations/{id}` | Delete conversation session and any persisted messages | `204 No Content` |

### Persistent Memory API (Explicit Approval Required)
| Method | Endpoint | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/memories` | Save personal memory (strictly requires `explicitly_approved: true`) | `201 Created` |
| `GET` | `/memories` | List all explicitly saved personal memories | `200 OK` |
| `DELETE` | `/memories/{id}` | Delete personal memory | `204 No Content` |

### Local Assistant (Ollama)

Genesis Shadow sends prompts only to a numeric loopback address (default 127.0.0.1:11434). Before each prompt, it checks Ollama's local model list and rejects entries marked remote or cloud. It has no cloud fallback, sends no tool definitions, and never executes model output.

- Install Ollama and download a local model. Start it in a separate terminal with a command such as: ollama run llama3.
- The defaults are GENESIS_LOCAL_LLM_HOST=127.0.0.1, GENESIS_LOCAL_LLM_PORT=11434, and GENESIS_LOCAL_LLM_MODEL=llama3. Set these environment variables in the backend terminal to choose another loopback address, port, or model.
- Check model availability at GET /llm/status.
- Only explicitly saved memories are sent as context. Prior conversation turns are sent only when message storage was enabled for that conversation.
- If the model is offline, the API returns a local-only setup message. Action execution remains disabled with HTTP 501.

### Windows Telemetry & Diagnostics
| Method | Endpoint | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/devices/{id}/telemetry` | Ingest validated diagnostic system snapshot | `201 Created` |
| `GET` | `/devices/{id}/telemetry/latest` | Retrieve latest validated system status | `200 OK` |
| `GET` | `/devices/{id}/telemetry/explain` | AI natural-language explanation of laptop status | `200 OK` |

---

## 🛡️ Allowed Action Types

Only the following four proposal types are accepted by the Approval Gateway:
1. `get_system_status`: Read system diagnostics (battery, memory, CPU load).
2. `launch_app`: Launch an approved local application executable.
3. `list_selected_folder`: Read file entries within a user-approved folder.
4. `create_file`: Create a file at a designated path under human supervision.

Any other action string (e.g. `format_drive`, `shell_exec`, `delete_file`) will be rejected with `HTTP 400 Bad Request`.

---

## 🗄️ Persistence & Audit Storage

- Data is stored locally in SQLite (`backend/genesis.db`).
- All lifecycle events (`DEVICE_REGISTERED`, `PROPOSAL_CREATED`, `DECISION_RECORDED`, `PROPOSAL_EXPIRED`, `EXECUTION_ATTEMPTED_BLOCKED`, `TELEMETRY_SNAPSHOT_RECORDED`, `CONVERSATION_CREATED`, `CONVERSATION_MESSAGE_PERSISTED`, `PERSONAL_MEMORY_EXPLICITLY_SAVED`, `PERSONAL_MEMORY_DELETED`, `CONVERSATION_DELETED`) are recorded in an append-only audit table (`approval_audits`).
- Direct updates or deletions on `approval_audits` are rejected at both the application (ORM) and SQLite trigger level.
