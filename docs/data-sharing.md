# Data sharing

Data sharing gives data of a project to **consumers**: people and service accounts outside
it. All terms are in the
[glossary](https://github.com/moez-rd/ternakdata/blob/main/GLOSSARY.md).

| Part | What it is |
|---|---|
| **Query endpoint** | A `SELECT` query of the project with typed `:parameters`, run live on Spark on every call |
| **Collection** | A named set of query endpoints, the consumers who may call them, and the protocols it enables |
| **Consumer** | A person or service account that a collection is given to, without being a project member |
| **Protocol** | How consumers read a collection. Only **HTTP** today; a collection enables it by default |

Project owners create both under **Data sharing**, each in a list of its own. An endpoint can
be in several collections: changing it changes it in all of them, and deleting it takes it
out of them. Deleting a collection keeps its endpoints.

## Run-as account

Every endpoint names a [service account](./agents-and-mcp.md#service-accounts) of its project,
its **run-as account**: every call runs as it, whoever makes the call. Owners pick it, or
create one, in the endpoint's form; members see it on the endpoint's page. The API takes it
as `run_as_id` and shows it as `run_as`.

| When the account | What happens |
|---|---|
| Is disabled | Every call answers `409`. Members are told why; a consumer only that the endpoint is unavailable |
| May not read what the query names, or it is gone | The same: `409`, and only members are told what is missing |
| Is to be deleted | Refused with `409` while endpoints run as it, naming them |

A query reads what its account has a [grant](./projects-and-catalogs.md#grants) on, `read` or
`write`, and not what its caller may read. An endpoint saved without
[warns](./projects-and-catalogs.md#missing-grants).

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
GET /api/v1/projects/{project}/endpoints/{endpoint}/data?<param>=<value>&limit=<n>&format=<json|csv>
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
    "rows": [{"id": 104, "total": "148000.00"}],
    "truncated": false
  }
  ```
  `columns` keeps the query's order. Decimals, dates and timestamps are strings; binary
  values are base64. When two columns have the same name, the answer is `409`: give one an
  alias (`AS`).
- **CSV**: the header `X-Result-Truncated: true` says more rows existed beyond the limit.
- A missing or invalid value returns `400`, naming the parameter and its type.

## Who may call an endpoint

| Caller | May call |
|---|---|
| Project member | Every endpoint of the project, in a collection or not |
| Consumer | The endpoints of the collections given to them that enable the protocol. One such collection is enough |

To anyone else, and for any other endpoint, the answer is `404`, as if it did not exist.
MCP's `call_endpoint` counts as HTTP.

## Consumers

**Project owners** add consumers under **Consumers** on the collection's page:

- **People**, by email: they see its endpoints under **Shared with me** in the console.
- **Service accounts** of any project, by the ID on their page. One of another project is
  shown with it: "Sales / etl". They list their collections at
  `GET /api/v1/collections` (or MCP `list_shared_with_me`) and call the endpoints with a
  bearer token.

Consumers do **not** become project members. They see the collection's endpoints (name,
description, parameters) and their results, never the SQL, the tables or anything else in
the project. Removing a consumer, or taking an endpoint out of
the collection, takes effect at once.
