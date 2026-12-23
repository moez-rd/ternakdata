# Catalog without tables

A Spark catalog (`ternakdata.catalog.NoTables`) that holds no tables and refuses to look one
up or make one, saying what to write instead. It is in the runner image, for the Spark of
[Python runs](../python/README.md#default-catalog).

| Spark has it as | Because |
|---|---|
| `spark_catalog` | A table in Spark's own catalog would be lost with the run's container |
| The default catalog of a run without one | A name without a catalog is a mistake there: without this class, it would land in `spark_catalog` |

- Everything around tables works: temporary views, `MERGE` from one, `CALL`, `USE`, listing.
  So it has one namespace, `default`, and no functions.
- It refuses with an `IllegalArgumentException`, not "no such table", which Spark would replace
  with a message of its own. Only a path, as in ``SELECT * FROM csv.`volume://…` ``, is no such
  table: Spark then reads the path.

## Build and test

```sh
bun run spark-catalog:test        # docker build --target spark-catalog: compiles and tests
mvn -B -f runners/spark-catalog verify   # with Java 17+ and Maven
```
