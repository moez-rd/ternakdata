# Custom

Settings and a secret for a [Python ingestion](/ingestion#python-ingestions)'s code. Nothing
else reads it: Ternakdata does not connect with it. Try it with the
[Python Ingestion example](/examples/python-ingestion).

**Capabilities:** none.

## Connection

| Field | Description |
|---|---|
| `values` | Up to 20 `name`, `value` pairs, not secret, such as a base URL or an account id. Names are identifiers and unique |
| `has_secret` | Whether it holds a secret. Default `true` |
| `secret` | The secret, such as an API key. The code gets it; logs and errors never show it |

The code gets the values as one `settings` dict by name: `{"base_url": "https://…"}`.
