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
bun run console:api-types        # regenerate src/api/schema.ts from website/public/openapi.json (run docs:openapi first)
```

## Source layout

| Folder | What |
|---|---|
| `src/routes/` | The pages, as TanStack file routes |
| `src/features/<feature>/` | One per GLOSSARY term (`catalogs`, `ingestions`, `runs`, …): its queries in `api.ts`, its components and helpers, flat. Subfolders only for a set of one kind: `workspaces/editors/`, `connections/connectors/<kind>/` |
| `src/components/ui/` | The design system |
| `src/components/`, `src/lib/` | The shell and what no single feature owns |
| `src/api/` | The typed client (`client.ts`, the generated `schema.ts`) and `me.ts` |

A file belongs to the feature that owns it, even when others use it (`RunLog` is in `runs`).
Import files directly (`@/features/runs/RunLog`): there are no `index.ts` barrels.

## Layout

There is no top bar: every page sits beside one sidebar (`src/components/Sidebar.tsx`).

| Part | What |
|---|---|
| Project selector | Filters the caller's projects; links to All projects, and Create project for platform admins |
| Nav | Inside a project `PROJECT_NAV`, elsewhere `ACCOUNT_NAV`, both in `src/lib/nav.ts`: a page gets its item there, with who may see it |
| Account menu | Name and role, theme, the account and platform pages, log out |
| Backups mark | While there is a [warning about backups](../docs/backup.md#in-the-console): at the page's item, on the account button, and on the menu button under `md` |
| Icon rail | The sidebar collapses to 56px; the choice is kept in this browser. A route with `staticData: { editor: true }` starts collapsed |
| Under `md` | The sidebar is a drawer behind a menu button |

## Page templates

A page is built on one of five templates in `src/components/templates/`, and sets
`staticData: { template: true }` so the layout leaves the width and padding to it.

| Template | For | Parts |
|---|---|---|
| `ListPage` | All objects of one kind | Breadcrumb, title, "Create X"; a filter and count; a sortable table; an empty state, or "No matches" when filtered out |
| `DetailPage` | One object | Breadcrumb, title, status, the main action, a ⋯ menu ending in Delete; `ui/Tabs` below, one route per tab |
| `FormPage` | A create or edit form too large for a dialog | At most 640px; `FormSection` cards; Cancel and submit at the end |
| `EditorPage` | One file or query, full bleed | Toolbar with the path, save state and actions; a status bar |
| `Explorer` | A tree beside what is open in it | A panel that collapses and resizes (drag or arrow keys), kept in this browser; the main area |

A small create form (a name and a description) opens in `ui/Dialog` instead of a `FormPage`.
Confirmations use `ui/AlertDialog`.

### Patterns

| Rule | Example |
|---|---|
| A create button says what it makes | "Create ingestion", not "New" or "Add" |
| Success after a create or a change is a `Banner` with `onDismiss` at the top of the page it lands on, not a toast | "Created ingestion shop_orders." |
| A toast (`toast.add` from `src/lib/toast.ts`) is for what leaves the person where they are. Its type sets its look, time and announcement: `ok` for done, `info` for under way, `error` for failed | "Name saved.", "Started run 42" |
| An empty value is `-` | Last run `-` for an ingestion that never ran |
| No sentence under a page title that only repeats it | A detail page's one-line summary of what the object does is fine |

## Storybook

[Storybook](https://storybook.js.org) shows the shared components on their own, in every
state, in light and dark. It needs no control plane.

```sh
bun run console:storybook        # dev server at http://localhost:6006
bun run console:storybook:build  # static build (storybook-static/)
```

- A component's stories sit next to it, as `<Component>.stories.tsx`, written with
  `preview.meta()` and `meta.story()` from `#.storybook/preview`. A story with links
  takes the decorator `withRouter(path)` from `#.storybook/router`.
- The toolbar switches the theme by setting the `.light` or `.dark` class on `<html>`, as the
  console does; docs pages follow it too (`.storybook/ThemedDocsContainer.tsx`).
- **side-by-side** renders each story twice, light and dark. Popups portalled to `<body>`
  (Select lists, menus, dialogs) follow `<html>`, which stays light.
- The Accessibility panel runs axe on every story and reports violations as errors, such as
  low contrast.
