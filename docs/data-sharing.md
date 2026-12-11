# Data sharing

Data sharing gives data to **consumers**. Today it holds **query endpoints**: project
owners publish a parameterized `SELECT` query, and the endpoint runs it live against Spark
on every call, for dashboards, scripts and external consumers. All terms are in the
[glossary](https://github.com/moez-rd/ternakdata/blob/main/GLOSSARY.md).

A **query endpoint** turns a `SELECT` query with typed `:parameters` into an HTTP `GET`
URL (and MCP tool target).

## Defining parameters

Write placeholders as `:name` in your SQL query (`lowercase_letters_digits_underscores`,
excluding the reserved query-string names `format` and `limit`):

```sql
SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
       SUM(i.quantity * i.unit_price) AS total
FROM lab.shop_raw.orders o
JOIN lab.shop_raw.order_items i ON i.order_id = o.id
WHERE o.customer_id = :customer
  AND CAST(o.ordered_at AS DATE) >= :since
GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
ORDER BY o.id
```

Every `:name` in the SQL must match a declared parameter, and every declared parameter
must appear in the SQL. Values are bound as typed Spark literals—never interpolated into
SQL text—so parameters cannot inject SQL or stand in for table or column names.

| Parameter type | Accepted format | Example |
|---|---|---|
| `string` | Any text | `delivered` |
| `integer` | 64-bit signed whole number | `42` |
| `number` | Decimal or scientific notation | `12.50` |
| `boolean` | `true` or `false` | `true` |
| `date` | ISO date `YYYY-MM-DD` | `2026-12-31` |

A parameter without a `default` is required on every call.

## Calling a query endpoint over HTTP

```text
GET /api/v1/projects/{project}/endpoints/{endpoint}/data?<param>=<value>&limit=<n>&format=<json|csv>
```

| Query parameter | Behavior |
|---|---|
| `<param>=<value>` | Value for each endpoint parameter |
| `limit=<n>` | Cap returned rows to `n`, up to the endpoint's configured `max_rows` (default `1,000`, max `10,000`) |
| `format=csv` | Return `text/csv` with a header row instead of JSON |

- **JSON response** (`format=json`, default):
  ```json
  {
    "columns": [{"name": "id", "type": "bigint"}, {"name": "total", "type": "decimal(28,2)"}],
    "rows": [[104, "148000.00"]],
    "truncated": false
  }
  ```
  Decimals, dates and timestamps serialize as strings; binary values serialize as base64.
- **CSV response** (`format=csv`): Includes response header `X-Result-Truncated: true`
  when more rows existed beyond the limit.
- Invalid or missing parameter values return `400 Bad Request` naming the parameter and
  expected type.

## Consumers

All members of the project can call its endpoints. In addition, **project owners** can
add **consumers** under **Consumers** on the endpoint's page:

- **People** (by email address), who then see the endpoint under **Shared with me** in the
  console.
- **Service accounts** (by service account name or IdP subject), which can list their
  shared endpoints at `GET /api/v1/endpoints` (or MCP `list_shared_endpoints`) and call
  them with a bearer token.

Consumers do **not** become members of the project: they see only the endpoint's name,
description, parameter list and results—never its SQL query, tables or anything else in
the project. Removing a consumer revokes access immediately.
