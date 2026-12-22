# Data sharing

Data sharing gives data of a project to **consumers**: people and service accounts outside
it. All terms are in the
[glossary](https://github.com/moez-rd/ternakdata/blob/main/GLOSSARY.md).

| Part | What it is |
|---|---|
| **Share** | A named set of objects and its consumers. Project owners create it under **Data sharing** |
| **Query endpoint** | The only object a share holds today: a `SELECT` query with typed `:parameters`, run live on Spark on every call |
| **Consumer** | A person or service account that may read the share without being a project member |
| **Protocol** | How a share is read. Only **HTTP** today; a share enables it by default |

## Defining parameters

Write placeholders as `:name` in the endpoint's SQL (`lowercase_letters_digits_underscores`,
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
must appear in the SQL. Values are bound as typed Spark literals, never pasted into the
SQL text, so they cannot inject SQL or stand in for table or column names.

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
GET /api/v1/projects/{project}/shares/{share}/endpoints/{endpoint}/data?<param>=<value>&limit=<n>&format=<json|csv>
```

| Query parameter | Behavior |
|---|---|
| `<param>=<value>` | Value for each endpoint parameter |
| `limit=<n>` | Cap returned rows to `n`, up to the endpoint's `max_rows` (default `1,000`, max `10,000`) |
| `format=csv` | Return `text/csv` with a header row instead of JSON |

- **JSON** (default):
  ```json
  {
    "columns": [{"name": "id", "type": "bigint"}, {"name": "total", "type": "decimal(28,2)"}],
    "rows": [[104, "148000.00"]],
    "truncated": false
  }
  ```
  Decimals, dates and timestamps are strings; binary values are base64.
- **CSV**: the header `X-Result-Truncated: true` says more rows existed beyond the limit.
- A missing or invalid value returns `400`, naming the parameter and its type.
- A share without HTTP returns `403` on every call.

MCP's `call_endpoint` reads over HTTP too, so it follows the same switch.

## Consumers

Every project member can read the project's shares. **Project owners** add consumers
under **Consumers** on the share's page:

- **People**, by email: they see the share under **Shared with me** in the console.
- **Service accounts** of any project, by the ID on their page. One of another project is
  shown with it: "Sales / etl". They list their shares at
  `GET /api/v1/shares` (or MCP `list_shared_with_me`) and call the endpoints with a
  bearer token.

Consumers do **not** become project members. They see the share's endpoints (name,
description, parameters) and their results, never the SQL, the tables or anything else in
the project. Removing a consumer revokes access at once.
