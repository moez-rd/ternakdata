# Connector template

Start a connector by copying this folder. The contract tests tell you when it is complete.
What else a connector comes with is in
[CONTRIBUTING.md](../../../../../CONTRIBUTING.md#adding-a-connector).

1. **Copy** this folder to `src/ternakdata_connectors/<kind>/`, and `tests/_template/` to
   `tests/<kind>/`. The kind is lowercase letters, digits and underscores, such as `mysql`.
   Replace `example` with it and `Example` with its name (`MySql`) in every file.
2. **Fill in** the files:

   | File | Holds |
   |---|---|
   | `models.py` | `Settings` (how to reach the system) and `Source` (what an ingestion reads). The console builds its forms from their JSON Schema |
   | `probe.py` | `check`, and a method for each capability that needs one. Control plane; no dlt |
   | `read.py` | The dlt source for a run. Ingest runner |
   | `__init__.py` | The `Connector`: kind, title, secret, capabilities |

3. **Register** it: one line in `CONNECTORS` in `registry.py`.
4. **Add the example** the tests read from, in `examples/source-<kind>/` (dashes for
   underscores), and make `tests/<kind>/live.py` start it.
5. **Write the page** `docs/connectors/<kind>.md`.
6. **Check**: `bun run connectors:test` and `bun run connectors:check`. The tests in
   `tests/contract/` run for every registered connector, and fail with what is missing.

This folder is never registered. `tests/test_template.py` keeps it importable and valid.
