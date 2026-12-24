# Genesis Shadow

[![CI](https://github.com/Kushagra-nirmal/genesis-shadow/actions/workflows/ci.yml/badge.svg)](https://github.com/Kushagra-nirmal/genesis-shadow/actions/workflows/ci.yml)

Genesis Shadow is a personal AI assistant that runs locally on your own machine and coordinates your devices under strict user supervision. It has a FastAPI backend (the central hub and Approval Gateway), a non-privileged Windows telemetry agent, and a React + TypeScript web frontend.

The project is local-first by design: the backend binds to loopback (`127.0.0.1`), chat history is stored only if you opt in, long-term memories are saved only on your explicit request, and the local LLM client talks only to a loopback Ollama instance — there is no cloud fallback.

---

## 🔒 Security Golden Rule

> **Every device-changing action requires explicit user approval.**
> The assistant never modifies files, changes system settings, or sends external communications autonomously. Every proposed action must pass through the **Approval Gateway**: it is created as a pending proposal, bound to its exact parameters with a SHA-256 action-binding hash, and only takes effect after you approve it. Approvals are cryptographically signed, decisions are recorded in an append-only audit log, and direct execution is currently disabled (the execute endpoint returns HTTP 501) until the full execution-time checks are in place.

Other security measures in the code:

- API token authentication on all non-health endpoints (`backend/auth.py`)
- Signed approvals with replay/nonce protection (`backend/approval_signing.py`)
- Strict request validation (`extra='forbid'`) so injected fields are rejected
- Append-only audit table enforced by SQLite triggers and ORM listeners
- Device identity and credential handling for agents
- Local LLM client restricted to numeric loopback addresses, rejecting remote/cloud models

See [docs/architecture.md](docs/architecture.md) and the phase security reviews in [docs/](docs/) for the full design.

---

## ✨ Features

### Backend — FastAPI Approval Gateway (`backend/`)

35 API routes covering:

- **Health & device registry** — service health check, register/list devices
- **Approval Gateway** — propose actions, list approvals, record approve/deny decisions, inspect the audit trail (execution endpoint present but disabled with HTTP 501)
- **Conversations** — create/list/delete chat sessions; messages persisted only when you opt in (`store_messages=True`)
- **Persistent memory** — save memories only with explicit approval, plus memory suggestions, conflict detection/resolution, approve/reject/archive lifecycle
- **Local LLM** — status check and chat via a loopback Ollama instance (`backend/local_llm_client.py`); only explicitly saved memories are sent as context
- **Telemetry** — ingest validated device telemetry snapshots, fetch the latest snapshot, and get a natural-language explanation of device status
- **Capability assessment** — resource capability report per device
- **Task planning** — create, list, inspect, and cancel task plans
- **Context preview** — preview the assembled context before it is used

Backend services: `auth`, `approval_service`, `approval_signing`, `memory_service`, `task_service`, `telemetry_service`, `capability_service`, `context_service`, `context_assembly_service`, `local_llm_client`, with SQLite persistence via SQLAlchemy and schema migrations.

### Windows Agent (`windows-agent/`)

A lightweight, non-privileged diagnostic agent. It runs with standard user privileges (no administrator rights), performs read-only system queries only (battery, RAM, CPU load, disk space, uptime) using native Win32 APIs via `ctypes`, and reports validated telemetry snapshots to the backend. It cannot modify registry keys, delete files, or execute shell commands.

### Frontend (`frontend/`)

React 19 + TypeScript + Vite + Tailwind CSS 4 web UI with these pages:

- **Dashboard** — overview and key metrics
- **Chat** — talk to the assistant
- **Devices** — registered devices and their telemetry
- **Memory** — view and manage saved memories
- **Tasks** — task plans
- **Security** — approvals and audit/security status
- **Settings** — app settings

### Android Companion (`android/`)

**Planned, not yet implemented.** The `android/` folder currently contains no app code — see [android/README.md](android/README.md). The intended companion app will provide one-tap approval notifications and mobile status reporting.

---

## 🛠️ Tech Stack

| Part | Stack |
| :--- | :--- |
| Backend | Python, FastAPI, Uvicorn, SQLAlchemy, Pydantic, SQLite |
| Windows agent | Python (stdlib `ctypes` + Win32 APIs) |
| Frontend | React 19, TypeScript, Vite 8, Tailwind CSS 4, React Router, Lucide icons |
| Local LLM | Ollama (loopback only) |
| Tests | pytest + httpx (backend), Vitest + Testing Library (frontend) |

---

## 📁 Repository Structure

```text
genesis-shadow/
├── backend/          # FastAPI backend: Approval Gateway, memory, tasks, telemetry
├── windows-agent/    # Non-privileged Windows telemetry agent (read-only)
├── frontend/         # React + TypeScript + Vite web UI
├── android/          # Planned Android companion (not yet implemented)
├── docs/             # Architecture and phase security reviews
├── tests/            # Python test suite (pytest)
├── pytest.ini        # pytest configuration
├── LICENSE           # MIT License
└── README.md
```

---

## 🚀 Setup & Run

### 1. Backend

Prerequisites: Python 3.12+ (3.13 compatible).

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

> ⚠️ Bind to `127.0.0.1` only. Never expose this port to a LAN or the internet — it is a local prototype.

Once running:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

Optional local LLM: install [Ollama](https://ollama.com), pull a model (e.g. `ollama run llama3`), and the backend will use it via loopback. Defaults can be changed with `GENESIS_LOCAL_LLM_HOST`, `GENESIS_LOCAL_LLM_PORT`, and `GENESIS_LOCAL_LLM_MODEL` environment variables. Check availability at `GET /llm/status`.

See [backend/README.md](backend/README.md) for the full endpoint specification.

### 2. Frontend

Prerequisites: Node.js 18+.

```bash
cd frontend
npm install
npm run dev
```

Other scripts: `npm run build` (type-check + production build), `npm run preview`, `npm test` (Vitest).

### 3. Windows Agent

On the Windows laptop, with the backend running:

```bash
cd windows-agent
pip install -r requirements.txt
python agent.py
```

See [windows-agent/README.md](windows-agent/README.md) for configuration and the telemetry schema.

---

## 🧪 Tests

Backend (from the repository root, with the backend venv active):

```bash
pip install -r backend/requirements.txt
pytest
```

Frontend:

```bash
cd frontend
npm test
```

---

## 📸 Screenshots


---


## Screenshots

| Dashboard | Security Center | AI Chat |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Security Center](docs/screenshots/security.png) | ![AI Chat](docs/screenshots/chat.png) |

_Real screenshots: React frontend unlocked against the local FastAPI backend (loopback only, demo token, no real data)._

## 🗺️ Status & Roadmap

- ✅ Central backend & Approval Gateway (auth, signed approvals, audit log)
- ✅ Persistent memory with explicit-approval lifecycle
- ✅ Task planning, telemetry, capability assessment, context assembly
- ✅ Local-first LLM integration (loopback Ollama, no cloud fallback)
- ✅ Windows telemetry agent (read-only, non-privileged)
- ✅ Web frontend (Dashboard, Chat, Devices, Memory, Tasks, Security, Settings)
- ⏳ Action execution engine (endpoint present, intentionally disabled with HTTP 501)
- ⏳ Android companion app (planned — folder reserved, no code yet)

---

## 📄 License

MIT License — see [LICENSE](LICENSE). Copyright © 2026 Nirmal Sharma.
