# Phase 3.3 — Memory Lifecycle & Conflict Resolution

## API

All endpoints are served by the loopback-only FastAPI backend. Request models reject unknown fields.

| Method and path | Purpose | Success |
|---|---|---|
| `GET /memories` | List approved memories by default. Supports `status` and `category` filters. | `200` |
| `GET /memories/{id}` | Retrieve one memory record. | `200`, `404` |
| `POST /memories/suggest` | Store a candidate as `STAGED_FOR_APPROVAL`; never available to model context. | `201` |
| `POST /memories/{id}/approve` | Explicitly approve a staged candidate if no unresolved conflict exists. | `200`, `404`, `409` |
| `POST /memories/{id}/reject` | Reject a staged candidate. | `200`, `404`, `409` |
| `PUT /memories/{id}` | Correct an approved memory using copy-on-write. Requires `explicitly_approved: true`; returns the replacement. | `200`, `404`, `409` |
| `DELETE /memories/{id}` | Explicitly delete a memory. FTS5 cleanup is triggered by SQLite. | `204`, `404` |
| `GET /memories/conflicts` | List staged candidates that differ from an approved memory with the same entity and category. | `200` |
| `POST /memories/{id}/resolve` | Resolve a candidate using `REPLACE`, `COEXIST` (with a scope), or `CANCEL`. | `200`, `400`, `404`, `409` |

`POST /memories` remains the direct-save path and requires `explicitly_approved: true`. Conflict and invalid/repeated transition attempts return `409`; missing records return `404`. Suggested content, rejected content, and chat turns are not auto-approved or automatically ingested.

## State transitions

```mermaid
stateDiagram-v2
    [*] --> STAGED_FOR_APPROVAL: POST /memories/suggest
    [*] --> APPROVED: explicit direct save
    STAGED_FOR_APPROVAL --> APPROVED: explicit approve / resolve
    STAGED_FOR_APPROVAL --> REJECTED: reject / conflict CANCEL
    APPROVED --> ARCHIVED: archive
    APPROVED --> SUPERSEDED: correction / conflict REPLACE
    APPROVED --> APPROVED: conflict COEXIST (candidate gets separate scope)
```

All state changes use conditional database updates, so repeated or competing transitions cannot silently overwrite a winner. The replacement memory in a correction is created as `APPROVED` only in the same transaction as the explicitly authorized correction; the old approved row becomes `SUPERSEDED` and links to its replacement via `superseded_by_id`.

## Conflict rules

Conflict candidates are deterministic pairs of `STAGED_FOR_APPROVAL` and `APPROVED` rows where the normalized entity and category match but normalized content differs. Identical content is not a conflict. Different categories or entity scopes can coexist. `REPLACE` supersedes the selected approved row; `COEXIST` adds the user-provided scope to the candidate's entity key; `CANCEL` rejects the candidate. No contradiction is resolved automatically.

## Privacy and audit

SQLite FTS5 triggers index only `APPROVED` rows and remove entries when a row is archived, superseded, rejected, or deleted. Retrieval independently filters to approved rows. Lifecycle audit entries contain identifiers and transition metadata only; memory text is not copied into the audit ledger. `approval_audits` remains append-only. No schema migration is required.

The service is a local prototype: loopback binding and the local Ollama endpoint remain enforced, while action execution continues to return HTTP 501. The API has no cryptographic caller authentication; memory controls rely on explicit local operator actions and should not be exposed beyond loopback.
