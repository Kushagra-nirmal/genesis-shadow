# Genesis Shadow — Frontend

React + TypeScript + Vite web UI for Genesis Shadow, the local-first personal
AI assistant. It talks only to the local FastAPI backend (Approval Gateway) on
loopback (`127.0.0.1:8000`).

## Pages

- **Dashboard** — system overview, hardware telemetry, memory/task/approval counts
- **AI Chat** — chat with the local LLM (via the backend)
- **Memory Center** — staged/approved long-term memories
- **Task Manager** — task plans and their steps
- **Devices & Telemetry** — registered devices and telemetry snapshots
- **Security Center** — approval decisions and the immutable audit trail
- **Settings** — local preferences

## Security notes

- The API bearer token is kept **only in React memory** for the session —
  never in local storage, cookies, or on disk. Reloading the page locks the
  interface again.
- Every device-changing action still needs explicit approval through the
  backend Approval Gateway; the UI cannot bypass it.

## Develop

```bash
npm ci
npm run dev      # Vite dev server
npm test         # Vitest suite
npm run build    # type-check + production build into dist/
```

Start the backend first (see the repository root README) and unlock the UI
with the same `GENESIS_API_TOKEN` the backend was started with.
