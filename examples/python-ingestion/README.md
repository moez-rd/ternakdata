# Example: a Python ingestion

A dlt source in Python that reads the [example shop's REST API](../source-rest-api/) with
a custom connection: its customers, and the orders changed since the last run.

The ingestion's service account needs a [grant](../../docs/projects-and-catalogs.md#grants): `write` on the namespace it loads into, which the form offers.

See [Python Ingestion](../../docs/examples/python-ingestion.md) for setup and usage instructions.
