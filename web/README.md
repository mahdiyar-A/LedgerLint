# LedgerLint web

Vite + React 18 + TypeScript + Recharts, plain CSS. The UI is a thin client over the stateless API described in
`../docs/CONTRACTS.md`: it keeps the opaque session `token` and the latest `view` in React state (token mirrored to
`sessionStorage` so a refresh resumes), POSTs `{token, ...}` for every action and replaces token + view with the response.

## Run

```bash
cd web
npm install
npm run dev        # http://localhost:5173, proxies /api -> http://127.0.0.1:8000
```

Start the FastAPI backend on port 8000 in another terminal (see the repository root).

## Build

```bash
npm run build      # tsc --noEmit && vite build -> web/dist
npm run preview    # serve the built bundle
```

`web/dist` is static and can be served by Vercel or by FastAPI locally.

## Layout

- `src/api.ts` – typed fetch client (JSON + multipart), `ApiError` with `detail.code` / `detail.message`, ZIP download helper
- `src/types.ts` – mirrors the View / Finding / Proposal / Reconciliation types in CONTRACTS.md
- `src/App.tsx` – session state, busy label, error banner (403 `BLOCKED_BY_POLICY`, 409 `STALE_APPROVAL` rendered explicitly)
- `src/components/` – landing, workbench shell (header, stepper), Follow the Dollar lineage drawer, rules drawer, UI primitives
- `src/screens/` – Import, Mapping Studio, Inspection, The Exception Desk, Held to the Light (reconciliation), Export studio
- `src/format.ts` – money (integer cents to `$12,500.00`, negatives with `−`), counts, dates

All numbers shown come from the API view; nothing is hard-coded.
