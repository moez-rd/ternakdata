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

## Storybook

[Storybook](https://storybook.js.org) shows the shared components on their own, in every
state, in light and dark. It needs no control plane.

```sh
bun run console:storybook        # dev server at http://localhost:6006
bun run console:storybook:build  # static build (storybook-static/)
```

- A component's stories sit next to it, as `<Component>.stories.tsx`, written with
  `preview.meta()` and `meta.story()` from `#.storybook/preview`.
- The toolbar switches the theme by setting the `.light` or `.dark` class on `<html>`, as the
  console does.
- The Accessibility panel runs axe on every story and reports violations as errors, such as
  low contrast.
