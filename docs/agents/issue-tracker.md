# Issue tracker: Notion

Use the Notion connector. GitHub Issues are not used.

| What | Where |
|---|---|
| Overview | The "New architecture" page in the "Ternak Data Space" teamspace: <https://app.notion.com/p/43eeb5d71fdd8121855dcff220363b09>. It lists the phases, their status and the decisions |
| Spec | A page under "New architecture". A phase has one page: first its outline, then its spec |
| Ticket | A row in the "Tickets" database, `collection://433eb5d7-1fdd-81b1-97fa-000bb3b697a5` |

## Create a ticket

Create blockers first, so later tickets can point to them.

| Property | Value |
|---|---|
| Ticket | The title |
| Key | `TD-<n>`, one above the highest in the database |
| Order | The build order, continuing from the highest |
| Status | Not started |
| Area, Type | From the existing options |
| Blocked by | The tickets that must be done first |

The page body holds what to build, the acceptance criteria and a link to the spec.

## Work on a ticket

- **Find it**: by its Key. Read the page, its spec and its blockers.
- **Ready**: Status is "Not started" and every blocker is "Done".
- **Progress**: In progress → In review → Done.
- **On hold**: waits for a phase or a decision that has no ticket yet, as its page says. Do not start it.
- **Who writes the code**: the owner, from a step-by-step guide, unless they ask otherwise.

`/wayfinder` is not set up here. Ask before using it.
