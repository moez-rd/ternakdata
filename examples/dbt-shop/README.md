# Example: a dbt project for the shop

A dbt project that transforms the `shop_raw` tables into staging views, incremental Iceberg marts and data quality tests.

The transformation's service account needs a [grant](../../docs/projects-and-catalogs.md#grants): `write` on the catalog it builds in.

See [dbt Shop](../../docs/examples/dbt-shop.md) for setup and usage instructions.
