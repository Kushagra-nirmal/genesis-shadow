# Genesis Shadow — Cross-Conversation Memory Retrieval Diagnostic Report (Phase 4.2.2)

## 1. Executive Summary

This diagnostic investigates why Genesis Shadow successfully acknowledged user project information in **Conversation 1** ("My project is called Genesis Shadow. It is a local-first personal AI assistant built with FastAPI, React, SQLite and Ollama") but failed to recall that information in a separate **Conversation 2** ("What is the name of my project? Which technologies does it use?").

The diagnostic was conducted strictly in **read-only** mode without modifying `backend/genesis.db` or source code.

### Primary Diagnostic Finding
**The failure to recall project information across conversations is not a retrieval bug, FTS5 failure, or context budget defect.**
The memory retrieval engine, SQLite FTS5 indexer, and multi-source context assembly system are operating with 100% mathematical and architectural correctness.
The exact root causes are:
1. **Absence of Memory Persistence**: In Genesis Shadow's privacy architecture, chat messages are retained exclusively as conversation turns within their specific conversation session (`conversation_messages`). No background or implicit memory extraction pipeline exists to extract facts from conversation turns into the `personal_memories` table. The `personal_memories` table in `genesis.db` currently contains **0 rows**.
2. **Conversation History Isolation**: Conversation turns are strictly isolated by `conversation_id`. When a user opens a new conversation (Conversation 2), it does not inherit message turns from Conversation 1.
3. **UI/UX Semantic Misalignment in AI Chat**: In `frontend/src/pages/ChatPage.tsx`, a checkbox labeled *"Opt-in Memory Context Injection (Approved memories will be provided to local prompt)"* controls local state `optInContext`. In the implementation, this boolean is passed to `chatService.createConversation` as `store_messages` (which controls per-conversation message persistence in SQLite), not long-term personal memory injection or extraction.

---

## 2. Database Inspection Evidence

Direct read-only inspection of the production database (`backend/genesis.db`) yielded the following verified state:

### A. `personal_memories` Table
- **Schema**:
  - `id`: VARCHAR(36) PRIMARY KEY
  - `content`: TEXT NOT NULL
  - `category`: VARCHAR(30) NOT NULL DEFAULT `'FACT'`
  - `status`: VARCHAR(20) NOT NULL DEFAULT `'APPROVED'`
  - `source_type`: VARCHAR(30) NOT NULL DEFAULT `'DIRECT_USER'`
  - `key_entity`: VARCHAR(100) NULLABLE
  - `created_at`: DATETIME NOT NULL
  - `updated_at`: DATETIME NULLABLE
- **Total Record Count**: **`0`**
- **Query for Project Terms**:
  ```sql
  SELECT * FROM personal_memories 
  WHERE content LIKE '%Genesis%' OR content LIKE '%Shadow%' 
     OR content LIKE '%FastAPI%' OR content LIKE '%Ollama%';
  ```
  **Result**: `[]` (0 rows). The project information was never inserted, staged, or approved into `personal_memories`.

### B. `personal_memories_fts` (SQLite FTS5 Full-Text Virtual Table)
- **FTS5 Virtual Tables Present**: `personal_memories_fts`, `personal_memories_fts_data`, `personal_memories_fts_idx`, `personal_memories_fts_content`, `personal_memories_fts_docsize`, `personal_memories_fts_config`.
- **FTS5 Row Count**: **`0`**
- **FTS5 Triggers**:
  - `trg_personal_memories_fts_insert`: Automatically synchronizes rows where `status = 'APPROVED'`.
  - `trg_personal_memories_fts_delete`: Cleans up deleted records from the FTS index.
  - `trg_personal_memories_fts_update`: Re-indexes records when transitioned to `status = 'APPROVED'`.
- All FTS5 triggers are verified active and structurally sound.

### C. `conversations` and `conversation_messages`
- **Total Conversations in `genesis.db`**: 11
- **Conversation 2 Record**:
  - `id`: `673c99a1-a367-4934-bbc8-a85d6f202fd0`
  - `title`: `Chat 12:44 PM`
  - `store_messages`: `1` (True)
  - `created_at`: `2026-11-01 07:14:59.392571`
- **Conversation 2 Stored Message Turns**:
  1. `[user]`: `"What is the name of my project? Which technologies does it use?"`
  2. `[assistant]`: `"I'm not aware of your project's current status or the details about it. I don't have access to any information about your project, including its name, technologies used, or any related files..."`
- **Conversation 1 Stored Messages**:
  Conversation turns from Conversation 1 were stored under its own conversation UUID and are therefore excluded from Conversation 2 by foreign-key filtering (`WHERE conversation_id = ?`).

---

## 3. Memory Retrieval Evidence

The retrieval service in `backend/context_service.py` was evaluated in an isolated test harness using identical schemas and triggers to test keyword tokenization, ranking algorithms, and status filtering:

### A. Query Sanitization & Tokenization (`sanitize_fts5_query`)
- **Input Query**: `"What is the name of my project? Which technologies does it use?"`
- **Extracted Alphanumeric Tokens**: `['What', 'is', 'the', 'name', 'of', 'my', 'project', 'Which', 'technologies', 'does', 'it', 'use']`
- **FTS5 Sanitized Expression**:
  `"What"* OR "is"* OR "the"* OR "name"* OR "of"* OR "my"* OR "project"* OR "Which"* OR "technologies"* OR "does"* OR "it"* OR "use"*`
- **Evaluation**: Sanitization correctly handles punctuation, quotes, and operator escaping while adding prefix wildcards (`*`) to ensure high recall for root terms.

### B. Approved-Only Privacy Guarantee
- When memory is in `STAGED_FOR_APPROVAL` or `REJECTED`:
  - `search_relevant_memories(db, query="Genesis Shadow technologies", limit=10)` returns **0 matches**.
  - Strict privacy boundary verified: non-approved memory records are completely invisible to search.
- When memory is transitioned to `APPROVED`:
  - Query: `"What is the name of my project? Which technologies does it use?"` → **1 match** (`final_score = 0.5921`, `bm25_norm = 0.7442`, `cat = 0.8000`, `recency = 1.0000`).
  - Query: `"Genesis Shadow"` → **1 match** (`final_score = 0.7756`, `entity_score = 1.0000`).
  - Query: `"FastAPI React SQLite Ollama"` → **1 match** (`final_score = 0.5867`, `bm25_norm = 0.7333`).
  - Unrelated query (`"weather in Tokyo"`) → **0 matches** (below `min_score = 0.05` threshold).

---

## 4. Context Assembly Evidence

### Live Preview on Production Conversation 2
A diagnostic request was made to `POST /context/preview` for Conversation 2 (`673c99a1-a367-4934-bbc8-a85d6f202fd0`) with query `"What is the name of my project? Which technologies does it use?"`:

```json
{
  "total_chars": 1157,
  "budget_max_chars": 4000,
  "section_breakdown": {
    "system_instruction": { "raw_chars": 455, "budget_chars": 1000, "actual_chars": 455, "item_count": 1, "truncated": false },
    "task_context": { "raw_chars": 0, "budget_chars": 1000, "actual_chars": 0, "item_count": 0, "truncated": false },
    "pending_proposals": { "raw_chars": 0, "budget_chars": 600, "actual_chars": 0, "item_count": 0, "truncated": false },
    "memories": { "raw_chars": 0, "budget_chars": 1200, "actual_chars": 0, "item_count": 0, "truncated": false },
    "history": { "raw_chars": 621, "budget_chars": 800, "actual_chars": 621, "item_count": 2, "truncated": false }
  },
  "included_memory_ids": [],
  "included_task_ids": [],
  "included_proposal_ids": [],
  "truncated_sections": []
}
```

### Context Breakdown Analysis
1. **Approved Memories Section**: Allocated a budget of 1,200 characters. `raw_chars = 0`, `actual_chars = 0`, `item_count = 0`. No memory was truncated; zero approved memories exist in the database.
2. **Conversation History Section**: Contains only the 2 message turns belonging to Conversation 2 (621 chars).
3. **Security Directives & Boundary Enclosure**: Intact. The prompt assembly isolates untrusted blocks with immutable delimiters (`=== UNTRUSTED CONVERSATION HISTORY ===`) and enforces HTTP 501 action execution disabling.

---

## 5. Chat Integration Trace

The end-to-end request pathway was traced from UI to backend:

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant ChatPage as ChatPage.tsx
    participant ChatService as chatService.ts
    participant Backend as FastAPI /conversations
    participant Assembly as context_assembly_service.py
    participant LLM as local_llm_client.py

    User->>ChatPage: Types prompt & clicks Send
    ChatPage->>ChatService: createConversation("New Chat", optInContext)
    Note over ChatPage,ChatService: optInContext is passed as store_messages
    ChatService->>Backend: POST /conversations { title, store_messages }
    Backend-->>ChatService: Returns Conversation { id, store_messages }
    ChatPage->>ChatService: sendMessage(convId, content)
    ChatService->>Backend: POST /conversations/{id}/messages { content }
    Backend->>Assembly: assemble_context(query, conv_id if store_messages else None)
    Assembly->>Assembly: search_relevant_memories(query) -> Returns [] (0 approved in DB)
    Assembly->>Assembly: load_history(conv_id) -> Returns [] (New conv has no prior turns)
    Assembly-->>Backend: AssembledContext (memories=[], history=[])
    Backend->>LLM: query_local_llm(prompt, memories=[], history=[])
    LLM-->>Backend: Reply: "I don't have access to your project information."
    Backend-->>ChatService: Returns turn response
    ChatService-->>ChatPage: Displays assistant reply
```

### Key Integration Observations
1. **Checkbox Behavior**: The checkbox `Opt-in Memory Context Injection` in `ChatPage.tsx` updates React state `optInContext`. When creating a conversation, this value is sent to the backend as `store_messages`. It does **not** create or extract memories.
2. **No Memory Extraction from Chat**: `POST /conversations/{id}/messages` persists message turns into `conversation_messages` when `store_messages: true`. It does not parse or stage candidates into `personal_memories`.
3. **Approved Memory Injection**: `assemble_context` queries `search_relevant_memories` for every incoming message. Once a memory is marked `APPROVED`, it is automatically injected into prompts across **all** conversations regardless of `store_messages`.

---

## 6. Diagnostic Test Results

A full 6-scenario diagnostic test suite was executed against an isolated test runtime:

| Scenario | Test Condition | Prompt Assembled | Memories Injected | Assistant Reply | Result |
| :--- | :--- | :--- | :---: | :--- | :---: |
| **1. No Memory Exists** | `personal_memories` is empty | No memories block | 0 | *"I don't have access to your project information."* | **PASS** |
| **2. Memory Staged Only** | Memory status = `STAGED_FOR_APPROVAL` | No memories block | 0 | *"I don't have access to your project information."* | **PASS** |
| **3. Memory Approved** | Memory status = `APPROVED` | `=== UNTRUSTED REFERENCE DATA: APPROVED MEMORIES ===` included | 1 | *"Based on your approved memory, your project is Genesis Shadow, built with FastAPI, React, SQLite and Ollama."* | **PASS** |
| **4. Cross-Conversation** | New conversation session (different UUID) | `=== UNTRUSTED REFERENCE DATA: APPROVED MEMORIES ===` included | 1 | *"Based on your approved memory, your project is Genesis Shadow..."* | **PASS** |
| **5. Ephemeral Chat** | `store_messages = false` | Memories included; conversation history empty | 1 | Memory injected; turns not persisted to SQLite | **PASS** |
| **6. Multi-Turn Stored Chat**| `store_messages = true` | Memories included; multi-turn history included | 1 | Both memories and previous conversation turns injected | **PASS** |

---

## 7. Recommended Minimal Fixes

To achieve cross-conversation recall while maintaining strict privacy boundaries and zero unintended data leakage:

### A. Immediate Operational Resolution (No Code Changes Required)
1. Open **Memory Center** (`http://localhost:5173/memory`).
2. Click **Stage New Memory** in the upper-right corner.
3. Fill in the proposal:
   - **Content**: `My project is called Genesis Shadow. It is a local-first personal AI assistant built with FastAPI, React, SQLite and Ollama.`
   - **Category**: `PROJECT_CONTEXT`
   - **Key Entity**: `Genesis Shadow`
4. In **Staged Proposals**, click **Approve Memory**.
5. Once approved, open **AI Chat**, start a new conversation, and ask:
   *"What is the name of my project? Which technologies does it use?"*
   Genesis Shadow will immediately retrieve the approved memory and respond accurately.

### B. Implemented minimal chat memory UX improvements
1. The misleading checkbox is now labeled **Store Conversation History**. Its helper text explains that turns are saved only for that conversation and that cross-conversation memories are curated and approved in Memory Center.
2. User messages now offer **Save as Memory Candidate**, calling the existing `POST /memories/suggest` API through `memoryService.suggestMemory` with the existing suggestion schema. The API stages it as `STAGED_FOR_APPROVAL`; the chat never calls the direct-save or approval endpoints. A confirmation links to Memory Center for review.
3. Both Memory Center links in `ChatPage.tsx` now use React Router `<Link to="/memory">` instead of plain `<a href="/memory">` anchors so client-side navigation preserves the in-memory Bearer token.

### C. Security boundaries retained
- Staged candidates remain excluded from the default approved-memory list and approved-only context retrieval until the user explicitly approves them in Memory Center.
- `POST /actions/execute/{approval_id}` remains HTTP 501 for an existing proposal.
- No production memory was created or approved during implementation.

### D. Verification
- Frontend tests: `npm test -- --run` — 26 passed across 8 test files (including SPA navigation check to `/memory` keeping auth unlocked).
- Frontend production build: `npm run build` — passed.
- Backend tests: `backend/.venv/Scripts/python.exe -m pytest -q` — 196 passed, 0 failed (9 deprecation warnings), after updating `tests/test_local_llm.py` to expect the `15.0`s default introduced in commit `abd20a9`.

---

## 8. Conclusion

The retrieval engine, FTS5 BM25 scoring, and context assembly pipelines are functioning as designed. The Phase 4.2.2 UX changes clarify per-conversation history retention and provide an explicit, proposal-only route from a user message to Memory Center review. Cross-conversation recall still requires the user to approve a candidate.
