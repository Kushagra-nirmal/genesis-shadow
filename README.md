# Genesis Shadow

Genesis Shadow is a personal AI assistant designed to securely coordinate across a Windows laptop and an Android mobile device under strict user supervision.

---

## 🔒 Security Golden Rule

> **Every device-changing action requires explicit user approval.**
> The AI assistant never performs modifications, deletes or alters files, executes system settings changes, or sends external communications autonomously. All operations requiring state changes must pass through the **Approval Gateway**.

---

## 📁 Repository Structure

```text
GenesisShadow/
├── backend/            # Central FastAPI orchestration hub and Approval Gateway
├── windows-agent/      # Local non-privileged Windows background service
├── android/            # Android companion application (approvals & mobile context)
├── docs/               # System documentation and architecture specifications
│   └── architecture.md # Architectural blueprint and security design
├── tests/              # Test suites (unit tests, security gateway verification)
├── .gitignore          # Environment, secret, Android, Windows, and build exclusions
└── README.md           # Project roadmap, setup instructions, and stage breakdown
```

---

## 🗺️ Planned Development Stages

1. **Phase 1: Setup & Environment (Current)**
   - Initial workspace creation, developer tool verification (Python, Git), directory skeleton, and baseline documentation.
   - Zero dependencies, zero network exposure, zero background daemons.

2. **Phase 2: Central Backend & Approval Gateway**
   - FastAPI REST & WebSocket orchestrator running locally on loopback (`127.0.0.1`).
   - Human-in-the-loop state machine (`PENDING_APPROVAL` -> `APPROVED` / `REJECTED`).
   - SQLite append-only local audit log.

3. **Phase 3: Windows Agent (Non-Privileged)**
   - Native Windows service running under standard user privileges (no administrator rights needed).
   - Read-only diagnostics and staged action executors requiring gateway signature.

4. **Phase 4: Android Companion App**
   - Mobile client providing one-tap notification approvals and mobile status reporting.

5. **Phase 5: Local-First AI Integration**
   - Offline-capable reasoning using local LLM inference engines (e.g., Ollama / llama.cpp).
   - Strict tool-calling schema with explicit approval barriers.

---

## 🚀 Getting Started

See [docs/architecture.md](docs/architecture.md) for detailed architectural blueprints and security models.
