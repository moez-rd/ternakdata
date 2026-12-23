# Contributing

The rules for working on Ternakdata, for people and coding agents alike. How the parts
fit together is in [docs/architecture.md](docs/architecture.md).

## Language: English only

Everything in this repository must be written in English: code, identifiers, comments, docs, config files, log and CLI messages, and commit messages.

## Documentation: dense, short, clear

Write every document (READMEs, docs, examples, comments) to be dense, short, clear and easy to understand:

- Say each thing once, in the fewest words that keep it clear.
- Plain words and short sentences. Explain a term the first time it is used.
- Prefer a table, a list or a diagram to a paragraph when it reads faster.
- Describe what is there now. Keep each fact in one place and link to it from elsewhere.
- Leave out what the code, the config or `--help` already shows.

## Testing

Run what the change can break, and the slow parts once:

| When | Run |
|---|---|
| While you write | The tests of the folder you change, such as `bun run control-plane:test tests/jobs` |
| Before the work is done, once | All tests and the `:check` of each part you changed |
| Only when that part changed | `console:build`, `console:storybook:build`, `docs:build` |
| Only when the change is about Spark, Lakekeeper, storage or run containers | The real stack. Other changes wait for the ticket that proves the phase |

CI repeats all of this except `console:test`, `console:storybook:build` and the real stack. After a fix, run the tests that failed again, not all of them.

## Adding a connector

A connector is one folder and one registry line. Start from
[`_template`](packages/connectors/src/ternakdata_connectors/_template/README.md), which
holds the steps. You touch five places:

| Place | What |
|---|---|
| `packages/connectors/src/ternakdata_connectors/<kind>/` | The connector, copied from `_template`, and its `tests/<kind>/live.py` |
| `packages/connectors/src/ternakdata_connectors/registry.py` | One line in `CONNECTORS` |
| `examples/source-<kind>/` | A source to try it on, with a README.md (dashes for underscores) |
| `docs/connectors/<kind>.md` | Its page: capabilities, connection fields, ingestion fields |
| `console/src/features/connections/connectors/<kind>/` | Only if the generated form is not enough |

The connector is complete when `bun run connectors:test` and `bun run connectors:check` pass.
The contract tests (`packages/connectors/tests/contract/`) run for every registered
connector against its example, and fail with what is missing. They check that:

- settings and source round-trip through JSON;
- `check` accepts the example and refuses a wrong secret, in a message without any secret;
- `list_objects` and `sample` work where the connector declares them;
- `read` loads a table of the example, or for a connector that reads files, gives their bytes;
- the example folder, the docs page and `live.py` exist.

## Project status: unstable

This project is **unstable**. The owner is still its only user, so there is no data or installation belonging to anyone else to protect.

As a result:

- **The architecture can change at any time, and breaking changes are normal.** Redesigning the architecture, replacing a technology, moving or renaming parts of the code, and changing APIs are routine work here, not exceptions. Make such a change completely: update or remove everything that depends on the old design, including code, tests, configuration, compose files and docs. Do not keep the old design next to the new one, and do not add compatibility layers, deprecation paths or fallbacks for it.
- **Database schema changes go into a single migration file.** Edit the existing initial migration. Do not add a new migration file for each change.
- **After a breaking change, wipe all data and rebuild from scratch.** A breaking change is anything that makes existing data stale: an edited migration, a changed storage layout, or a renamed or removed field. Do not preserve, migrate or back up the old data, and do not ask first. Wipe every store together, so PostgreSQL (with OpenFGA's grants), Lakekeeper and RustFS never disagree:

  ```sh
  docker compose down -v   # removes only this project's volumes
  docker compose up -d
  ```

- **Credential changes are not a concern.** Passwords, encryption keys and `.env` contents can be regenerated at any time. No rotation plan, credential migration, or warning about old data becoming unreadable is needed.
- **No backward compatibility is required** for anything: database schema, configuration, APIs, file layout or data.

These rules apply until the project status is changed in this file.
