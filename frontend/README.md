# ProspectAI frontend

React 19 + TypeScript + Vite, with TanStack Query, React Router, Tailwind v4 and shadcn/ui.
Every page talks to the real FastAPI backend; there is no mock data in the app.

## Running

The dev server proxies `/api` and `/health` to the backend, `http://localhost:8000` by default.

```bash
npm install
npm run dev
```

To point the proxy at a backend on another port, set `VITE_API_PROXY_TARGET`. To call an API on
another origin without the proxy, set `VITE_API_BASE_URL` at build time; that origin must be in
the backend's `CORS_ORIGINS`, since the refresh cookie needs credentialed requests.

```bash
VITE_API_PROXY_TARGET=http://localhost:8001 npm run dev
```

Sign in with a seeded demo user (see the backend seed script).

## Checks

```bash
npm run typecheck
npm run lint
npm test
npm run build
```

## End-to-end tests

Playwright runs against the full Docker Compose stack. The script below starts a throwaway
copy of it on separate ports (web on 8180) with fresh volumes and generated secrets, seeds
it, runs the suite and tears it down. It never touches your development database.

```bash
npx playwright install chromium   # once
../scripts/e2e.sh                 # add --keep to leave the stack up afterwards
```

The README screenshots come from the same stack:

```bash
E2E_SCREENSHOTS=1 ../scripts/e2e.sh --project=screenshots
```

## Production image

`Dockerfile` builds the app and serves it from unprivileged nginx on port 8080. nginx proxies
`/api` to the `api` service on the same origin (see `nginx.conf`), so no CORS setup is needed.
Docker Compose runs it as the `web` service.

## API types

`src/lib/api/schema.d.ts` is generated from the backend's OpenAPI schema. Regenerate it after any
backend schema change; the type-check then flags every page affected:

```bash
OPENAPI_URL=http://localhost:8000/openapi.json npm run gen:api
```

## Layout

- `src/pages/` — one lazily loaded module per route
- `src/features/` — pieces specific to one area (score panel, approval controls, agent run parsing)
- `src/components/` — layout shell, shared states and badges; `ui/` holds the shadcn primitives
- `src/api/` — TanStack Query hooks per resource
- `src/lib/api/` — the typed client, session handling and error envelope
- `src/test/` — msw server, fixtures typed against the generated schema, and a render helper
