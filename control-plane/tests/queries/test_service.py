import pytest

from control_plane.queries.service import QueryNotAllowedError, check_query

CATALOGS = ["prod", "lab"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM prod.bronze.orders",
        "select id from PROD.bronze.orders where id > 1 order by id",
        "SELECT * FROM `prod`.`bronze`.`orders`",
        "SELECT * FROM prod.sales.eu.orders",
        "SELECT * FROM prod.bronze.orders.snapshots",
        "SELECT * FROM prod.bronze.orders VERSION AS OF 1",
        "SELECT o.id FROM prod.bronze.orders o JOIN lab.bronze.refunds r ON o.id = r.order_id",
        "WITH recent AS (SELECT * FROM prod.bronze.orders) SELECT count(*) FROM recent",
        "SELECT * FROM prod.bronze.orders UNION ALL SELECT * FROM lab.bronze.orders",
        "SELECT id FROM prod.bronze.orders WHERE id IN (SELECT id FROM lab.bronze.orders)",
        "SELECT 1 + 1, explode(array(1, 2))",
        "SELECT 1;",
        "SELECT path, length FROM binaryFile.`volume://prod/files/landing/`",
        "SELECT * FROM `binaryfile`.`volume://prod/files/landing`",
        "SELECT * FROM csv.`volume://lab/files/landing/2026/*.csv`",
        "SELECT input_file_name() FROM parquet.`volume://prod/files/landing/orders.parquet`",
        "SELECT * FROM prod.files.`volume://lab/x/y`",
    ],
)
def test_allowed(sql: str) -> None:
    check_query(sql, CATALOGS)


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("INSERT INTO prod.bronze.orders VALUES (1)", "Only queries that read"),
        ("WITH t AS (SELECT 1) INSERT INTO prod.bronze.orders SELECT * FROM t", "Only queries"),
        ("DROP TABLE prod.bronze.orders", "Only queries that read"),
        ("SET spark.sql.variable.substitute=true", "Only queries that read"),
        ("CACHE TABLE t AS SELECT 1", "Only queries that read"),
        ("SELECT 1; SELECT 2", "exactly one statement"),
        ("SELECT * FROM prod.bronze.orders; DROP TABLE prod.bronze.orders", "exactly one"),
        ("", "exactly one statement"),
        ("SELECT * FROM finance.bronze.orders", "with a catalog of this project"),
        ("SELECT * FROM spark_catalog.default.t", "with a catalog of this project"),
        ("SELECT * FROM bronze.orders", "with a catalog of this project"),
        ("SELECT * FROM orders", "with a catalog of this project"),
        ("SELECT * FROM csv.`/etc/passwd`", "from volumes only"),
        ("SELECT * FROM text.`file:///etc/passwd`", "from volumes only"),
        ("SELECT * FROM text.`s3a://bucket/volumes/x`", "from volumes only"),
        ("SELECT * FROM json.`volume://finance/files/landing/a.json`", "not one of this project"),
        ("SELECT * FROM json.`volume://prod/files/landing/../../x`", "volume://prod"),
        ("SELECT * FROM json.`volume://prod/files`", "volume://<catalog>"),
        ("SELECT * FROM delta.`volume://prod/files/landing/t`", "with a catalog of this"),
        ("SELECT * FROM prod.`volume://prod/files/landing/t`", "with a catalog of this"),
        ("SELECT * FROM range(10)", "Table functions are not allowed"),
        ("SELECT * FROM IDENTIFIER('prod.bronze.orders')", "Table functions are not allowed"),
        ("SELECT reflect('java.lang.System', 'getenv', 'HOME')", "reflect is not allowed"),
        ("SELECT JAVA_METHOD('java.lang.Math', 'abs', -1)", "java_method is not allowed"),
        ("SELECT ${spark.sql.catalog.prod.token}", "Could not parse the query"),
    ],
)
def test_refused(sql: str, message: str) -> None:
    with pytest.raises(QueryNotAllowedError, match=message):
        check_query(sql, CATALOGS)


def test_a_cte_name_is_not_a_table_elsewhere() -> None:
    # "recent" names the CTE, so it needs no catalog; "orders" is a real table and does.
    with pytest.raises(QueryNotAllowedError, match="orders"):
        check_query("WITH recent AS (SELECT 1) SELECT * FROM recent, orders", CATALOGS)


def test_named_parameters_are_collected_in_one_pass() -> None:
    params = check_query(
        "SELECT * FROM prod.bronze.orders WHERE id = :id AND day >= :since", CATALOGS
    )
    assert params == {"id", "since"}


def test_question_marks_and_colons_in_strings_are_not_parameters() -> None:
    params = check_query("SELECT 'why?', ':not_a_param' FROM prod.bronze.orders", CATALOGS)
    assert params == set()


def test_positional_parameter_is_refused() -> None:
    with pytest.raises(QueryNotAllowedError, match=r"\? is not allowed"):
        check_query("SELECT * FROM prod.bronze.orders WHERE id = ?", CATALOGS)


def test_identifier_parameter_is_refused() -> None:
    with pytest.raises(QueryNotAllowedError, match="cannot name a table or a column"):
        check_query("SELECT IDENTIFIER(:col) FROM prod.bronze.orders", CATALOGS)
