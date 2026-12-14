# Console

Ternakdata's web UI (React 19, TanStack Router and Query, Vite). In Docker Compose, it is
built into the [`control-plane`](../control-plane) image and served under `/console` on the
same origin as `/api/v1` and `/auth`.

```sh
docker compose up -d             # served at http://localhost:8000/console/
docker compose up -d --build     # rebuilds after changing console/ or control-plane/
```

## Development

To work on the console with hot reload against a running control plane at port `8000`
(either the container or `bun run control-plane:dev`):

```sh
bun run console:dev              # Vite dev server at http://localhost:5173/console/
bun run console:lint             # ESLint
bun run console:build            # TypeScript check + production build (dist/)
bun run console:api-types        # regenerate src/api/schema.ts from docs/public/openapi.json (run docs:openapi first)
```
