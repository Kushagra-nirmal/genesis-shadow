# Genesis Shadow — Phase 4.2: Initial Workspace Inspection & API Inventory

**Document Version:** 1.0.0  
**Phase:** 4.2 — Unified Assistant Interface  
**Date:** 2026-11-01  
**Project Directory:** `C:\Users\01234\Downloads\Genesis\GenesisShadow`  

---

## 1. Executive Inspection Summary

Prior to constructing the Phase 4.2 frontend application, a complete architectural inspection of the workspace, backend services, schema definitions, and testing harnesses was performed.

### Findings
- **Backend Service:** FastAPI running on `127.0.0.1:8000` with 34 distinct endpoints across health, device registry, approvals, audit ledger, conversation memory, personal facts/preferences, local LLM telemetry, task intelligence, capability planning, and prompt context preview.
- **Security Boundaries:** Strict loopback binding (`127.0.0.1`), mandatory constant-time bearer authentication (`GENESIS_API_TOKEN` $\ge 32$ chars, fail-closed), append-only immutable audit logs, SQLite foreign key enforcement, and action execution disabled guard (`POST /actions/execute/{id}` returning `HTTP 501`).
- **Frontend State:** No frontend files (`package.json`, `vite.config.ts`, `src/`) previously existed in `GenesisShadow/`. Node.js (`v26.11.1`) and npm (`11.20.0`) are installed and ready.
- **Test Baseline:** 191 automated pytest tests passing (100% pass rate).

---

## 2. Complete API Inventory

| Method | Endpoint | Auth Required | Operation Type | Request Schema | Response Schema | Description & Safe UI Presentation |
|---|---|:---:|:---:|---|---|---|
| `GET` | `/` | No | Read-Only | None | `HealthResponse` | Gateway service status and version (`healthy`, `0.2.0`). |
| `POST` | `/devices` | **Bearer** | Consequential | `DeviceCreate` | `DeviceResponse` | Register a new device for local tracking. |
| `GET` | `/devices` | **Bearer** | Read-Only | None | `List[DeviceResponse]` | Retrieve list of registered devices. |
| `POST` | `/actions/propose` | **Bearer** | Consequential | `ProposalCreate` | `ProposalResponse` | Stage a new action proposal in `PENDING` state. |
| `GET` | `/approvals` | **Bearer** | Read-Only | Query: `status` | `List[ProposalResponse]` | List approval proposals with optional status filter. |
| `POST` | `/approvals/{id}/decide` | **Bearer** | **User-Confirmed** | `DecisionCreate` | `ProposalResponse` | Human-in-the-loop decision (`approve` or `deny`). |
| `POST` | `/actions/execute/{id}` | **Bearer** | **DISABLED** | None | `HTTP 501` | **Disabled guard:** Unconditionally returns `501 Not Implemented`. |
| `GET` | `/audit` | **Bearer** | Read-Only | None | `List[AuditLogResponse]` | Immutable event ledger (sorted newest first). |
| `POST` | `/conversations` | **Bearer** | Consequential | `ConversationCreate` | `ConversationResponse` | Create conversation; `opt_in_retention` defaults to `False`. |
| `GET` | `/conversations` | **Bearer** | Read-Only | None | `List[ConversationResponse]` | List existing conversation records. |
| `POST` | `/conversations/{id}/messages` | **Bearer** | Consequential | `ConversationMessageCreate` | `ConversationTurnResponse` | Send text to local LLM; returns `{stored, reply}`. |
| `GET` | `/conversations/{id}/messages` | **Bearer** | Read-Only | None | `List[ConversationMessageResponse]` | Fetch history if opted-in. |
| `DELETE` | `/conversations/{id}` | **Bearer** | **User-Confirmed** | None | `204 No Content` | Delete conversation history. |
| `POST` | `/memories` | **Bearer** | **User-Confirmed** | `PersonalMemoryCreate` | `PersonalMemoryResponse` | Save approved personal memory (`confirmed_by_user=True`). |
| `POST` | `/memories/suggest` | **Bearer** | Consequential | `PersonalMemorySuggestionCreate` | `PersonalMemoryResponse` | Stage suggestion (`STAGED_FOR_APPROVAL`). |
| `GET` | `/memories` | **Bearer** | Read-Only | Query: `status`, `category` | `List[PersonalMemoryResponse]` | List memories (default filter: `APPROVED`). |
| `GET` | `/memories/conflicts` | **Bearer** | Read-Only | None | `List[MemoryConflictPair]` | List conflicting memory pairs. |
| `GET` | `/memories/{id}` | **Bearer** | Read-Only | None | `PersonalMemoryResponse` | Retrieve single memory by identifier. |
| `POST` | `/memories/{id}/approve` | **Bearer** | **User-Confirmed** | None | `PersonalMemoryResponse` | Transition staged memory to `APPROVED`. |
| `POST` | `/memories/{id}/reject` | **Bearer** | **User-Confirmed** | None | `PersonalMemoryResponse` | Transition staged memory to `REJECTED`. |
| `POST` | `/memories/{id}/archive` | **Bearer** | **User-Confirmed** | None | `PersonalMemoryResponse` | Transition approved memory to `ARCHIVED`. |
| `PUT` | `/memories/{id}` | **Bearer** | **User-Confirmed** | `PersonalMemoryCorrection` | `PersonalMemoryResponse` | Copy-on-write correction; creates new, supersedes old. |
| `POST` | `/memories/{id}/resolve` | **Bearer** | **User-Confirmed** | `MemoryConflictResolution` | `PersonalMemoryResponse` | Resolve conflict between existing and suggested memory. |
| `DELETE` | `/memories/{id}` | **Bearer** | **User-Confirmed** | None | `204 No Content` | Soft/hard delete memory record. |
| `GET` | `/llm/status` | **Bearer** | Read-Only | None | `Dict[str, Any]` | Local Ollama daemon status (`127.0.0.1:11434`). |
| `POST` | `/devices/{id}/telemetry` | **Bearer** | Consequential | `TelemetrySnapshotCreate` | `TelemetrySnapshotResponse` | Submit diagnostic system snapshot from agent. |
| `GET` | `/devices/{id}/telemetry/latest` | **Bearer** | Read-Only | None | `TelemetrySnapshotResponse` | Retrieve most recent hardware telemetry snapshot. |
| `GET` | `/devices/{id}/telemetry/explain` | **Bearer** | Read-Only | None | `TelemetryExplanation` | AI natural-language performance diagnosis. |
| `GET` | `/devices/{id}/capability` | **Bearer** | Read-Only | None | `ResourceCapabilityAssessment` | Deterministic workload classification (`NORMAL`, etc.). |
| `POST` | `/tasks/plan` | **Bearer** | Consequential | `TaskPlanRequest` | `TaskPlanResponse` | Decompose user goal into subtasks & auto-stage proposals. |
| `GET` | `/tasks/plans` | **Bearer** | Read-Only | Query: `status`, `risk`, `limit` | `List[TaskPlanResponse]` | List task execution plans. |
| `GET` | `/tasks/plans/{id}` | **Bearer** | Read-Only | None | `TaskPlanResponse` | Retrieve task plan, subtasks, and proposal status. |
| `POST` | `/tasks/plans/{id}/cancel` | **Bearer** | **User-Confirmed** | None | `TaskPlanResponse` | Cancel task plan and expire pending proposals. |
| `POST` | `/context/preview` | **Bearer** | Read-Only | `ContextPreviewRequest` | `ContextPreviewResponse` | Read-only budget preview and section packing breakdown. |

---

## 3. UI Presentation Safety Rules

1. **Authentication:** All requests except `GET /` must include `Authorization: Bearer <token>`.
2. **In-Memory Credential:** Token is entered once via unlock modal, held strictly in React in-memory state, and cleared upon logout or auth failure. Never stored in `localStorage`, `sessionStorage`, `IndexedDB`, or cookies.
3. **Execution Guard:** `POST /actions/execute/{id}` is presented as permanently disabled (`HTTP 501 Not Implemented`). No UI controls may trigger execution.
4. **Honest Data Rendering:** If telemetry, capability, or Ollama is offline or unavailable, the UI explicitly displays "Telemetry Unavailable" or "Ollama Disconnected" rather than inventing placeholder values.
5. **Confirmation Dialogs:** Destructive or consequential actions (`approve`, `reject`, `delete`, `cancel`, `correct`) require an explicit confirmation modal before sending the API request.

---

## 4. Technology Stack & Project Plan

- **Framework:** React 19 / Vite 6 / TypeScript 5.
- **Routing:** React Router 7.
- **Styling & Components:** Tailwind CSS, Lucide React icons.
- **Charts:** Recharts.
- **Validation:** Zod for client-side forms.
- **Development Proxy:** Vite proxy to `http://127.0.0.1:8000`.
- **Testing:** Vitest + React Testing Library for frontend unit/integration tests; Pytest for backend regression.
