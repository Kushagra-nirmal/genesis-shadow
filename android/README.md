# Genesis Shadow — Android Companion (Planned)

> **Status: planned, not yet implemented.** This folder currently contains no Android app code. It is reserved for the future companion app so the repository structure matches the architecture in [../docs/architecture.md](../docs/architecture.md).

## Intended scope

When built, the Android companion app is planned to provide:

- One-tap approve/deny notifications for actions proposed through the backend's Approval Gateway
- Mobile device status reporting (telemetry) to the backend, following the same strict schema validation as the Windows agent
- The same security golden rule as the rest of Genesis Shadow: no device-changing action without explicit user approval

Until then, approvals are handled through the web frontend and the backend API. Nothing in this folder should be treated as a working Android application.
