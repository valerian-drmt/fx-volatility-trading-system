# fx-options-frontend

React 18 + TypeScript (strict) + Vite frontend for the FX options desk. Consumes the FastAPI backend (REST + WebSocket).

## Prerequisites

- **Node 22** (CI pins it; `package.json` requires `>=22.12`)
- FastAPI backend running on `http://localhost:8000` (see project root `README.md`)

## Quick start

```bash
cd frontend
npm ci
npm run dev
```

Vite dev server listens on <http://localhost:5173> and proxies `/api` and `/ws` to FastAPI.

## Scripts

| Script | Purpose |
|---|---|
| `npm run dev` | Vite dev server with HMR and backend proxy |
| `npm run build` | Type-check (`tsc -b`) then emit production bundle in `dist/` |
| `npm run preview` | Serve the built bundle on port 4173 |
| `npm run typecheck` | `tsc --noEmit`, strict mode |
| `npm run lint` | ESLint with `--max-warnings 0` |
| `npm run lint:fix` | ESLint auto-fix |
| `npm run format` | Prettier write |

## What the app is

The trading desk ("voldesk", `src/voldesk/`): eight views (one renders the repo's `docs/` folder) over one typed
client generated from the api's OpenAPI document (`src/api/schema.d.ts`,
`npm run gen:api`, checked for drift in CI), WebSocket hooks for the live
streams, zustand stores, Plotly charts. Tests: vitest with MSW
(`npm test`) and a Playwright boot smoke (`npm run test:e2e`). The design
is described in [`docs/architecture/frontend.md`](../docs/architecture/frontend.md).
