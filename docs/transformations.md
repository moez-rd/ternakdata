# Transformations

A **transformation** checks out a [dbt](https://docs.getdbt.com) project from a Git
repository and runs it on Spark Connect, writing Iceberg tables and views into the
catalogs of its Ternakdata project.

## Configuring a transformation

| Field | Description |
|---|---|
| `repository_url` | HTTPS Git repository URL (for example `https://github.com/org/analytics.git`). `file://` URLs are allowed only when `ALLOW_LOCAL_REPOSITORIES=true` is set on the control plane |
| `ref` | Branch or tag to check out (default `main`) |
| `subdirectory` | Folder inside the repository containing `dbt_project.yml` (empty for the repository root) |
| `git_username`, `git_token` | Optional credentials for private HTTPS repositories (`git_token` is encrypted at rest and write-only; `git_username` defaults to `x-access-token` when omitted) |
| `catalog` | Target catalog where dbt writes models (`spark.sql.defaultCatalog`) |
| `namespace` | Default Iceberg namespace for models that do not set `+schema` |

## How a run executes

1. Clones `--depth 1 --branch <ref>` of the repository into an isolated temporary folder
   and records the commit SHA on the run.
2. Opens a Spark Connect session configured with **every active catalog** of the project,
   setting the transformation's catalog as `spark.sql.defaultCatalog`.
3. Generates a temporary `profiles.yml` using dbt-spark's `session` method (`threads: 1`).
   Your repository does not need a `profiles.yml` and holds no credentials.
4. Runs `dbt deps` automatically if `packages.yml` or `dependencies.yml` is present, then
   runs the requested dbt command (`build`, `run` or `test`).
5. Records every model, test, seed and snapshot outcome (status, execution time, target
   relation and error message) on the run, then removes the temporary folder.

## Writing dbt projects for Ternakdata

See [`examples/dbt-shop`](https://github.com/moez-rd/ternakdata/tree/main/examples/dbt-shop)
for a complete working project.

### 1. Map `+schema` directly to Iceberg namespaces

By default, dbt prepends the target schema (`<default_namespace>_<custom_schema>`). Add
`macros/generate_schema_name.sql` so `+schema: shop_mart` writes directly to namespace
`shop_mart`:

```sql
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name is not none else target.schema }}
{%- endmacro %}
```

### 2. Use the Iceberg file format

Configure table and incremental models with `file_format='iceberg'`. Incremental models
support Iceberg `MERGE INTO` upserts:

```sql
{{
    config(
        materialized='incremental',
        file_format='iceberg',
        incremental_strategy='merge',
        unique_key=['order_id', 'line_no']
    )
}}
```

### 3. Reading sources across catalogs

`dbt-spark` has no `database` field: models always write into the transformation's target
catalog. Sources in the same catalog specify only the namespace:

```yaml
sources:
  - name: shop_raw
    schema: shop_raw
    tables:
      - name: orders
```

To read a source table from **another active catalog** in the same Ternakdata project,
qualify `schema` as `<catalog>.<namespace>`:

```yaml
sources:
  - name: raw_orders
    schema: raw_lake.shop_raw
    tables:
      - name: orders
```

## Run parameters

When clicking **Run now** or configuring a [job](./jobs-and-runs.md), you can customize:

| Parameter | Default | Description |
|---|---|---|
| `command` | `build` | `build` (models, tests, seeds, snapshots in DAG order), `run` (models only) or `test` (tests only) |
| `select` | `[]` | dbt node selectors, one per entry (`fct_daily_sales`, `+fct_daily_sales`, `tag:nightly`, `path:models/marts`). Empty runs all nodes |
| `exclude` | `[]` | dbt node selectors to skip |
| `full_refresh` | `false` | Rebuilds incremental models from scratch (applies to `build` and `run`) |
