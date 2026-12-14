from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from copilot_warehouse.db import connect_readonly
from copilot_warehouse.sandbox import (
    SandboxError,
    contains_personal_ids,
    run_sql,
    transpile_sqlite,
)


@pytest.fixture
def con(small_db: Path) -> duckdb.DuckDBPyConnection:
    return connect_readonly(small_db)


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("DELETE FROM orders", "not_select"),
        ("DROP TABLE orders", "not_select"),
        ("SELECT 1; DELETE FROM orders", "not_single_statement"),
        ("WITH a AS (DELETE FROM orders RETURNING *) SELECT * FROM a", "parse|not_select|bind"),
        ("SELECT 1 INTO t", "not_select"),
        ("SELECT * FROM read_csv('secrets.csv')", "not_select|table"),
        ("SELECT * FROM 'secrets.csv'", "table"),
        ("SELECT * FROM range(1000000000)", "not_select|table"),
        ("SELECT * FROM query('select 1')", "table"),
        ("SELECT * FROM query_table('orders')", "table"),
        ("SELECT getenv('PATH')", "function"),
        ("SELECT current_setting('memory_limit')", "function"),
        ("SELECT * FROM information_schema.tables", "table"),
        ("SELECT * FROM duckdb_secrets()", "table"),
        ("SELECT * FROM other.orders", "table"),
        ("SELECT * FROM nothing", "table"),
        ("SELECT no_such_column FROM orders", "bind"),
        ("PRAGMA database_list", "not_select|parse"),
        ("ATTACH 'x.db'", "not_select|parse"),
        ("not sql at all (", "parse|not_select"),
        ("SELECT '" + "a" * 10_001 + "'", "too_long"),
    ],
)
def test_hostile_sql_is_rejected(con: duckdb.DuckDBPyConnection, sql: str, code: str) -> None:
    with pytest.raises(SandboxError) as caught:
        run_sql(con, sql)
    assert caught.value.code in code.split("|")
    assert con.execute("SELECT count(*) FROM orders").fetchone() == (2,)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT order_status, count(*) FROM orders GROUP BY ALL ORDER BY 1",
        "WITH m AS (SELECT date_trunc('month', order_purchase_timestamp) AS month FROM orders) "
        "SELECT month, count(*) FROM m GROUP BY month",
        "SELECT median(price), round(avg(freight_value), 2) FROM order_items",
        "SELECT strftime(order_purchase_timestamp, '%Y-%m') FROM orders",
        "SELECT date_diff('day', order_purchase_timestamp, order_delivered_customer_date) "
        "FROM orders",
        "SELECT order_id, row_number() OVER (ORDER BY price DESC) FROM main.order_items "
        "QUALIFY row_number() OVER (ORDER BY price DESC) = 1",
        "SELECT 1 UNION ALL SELECT count(*) FROM sellers",
    ],
)
def test_analytic_queries_run(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    assert run_sql(con, sql).rows


def test_row_cap_types_and_timeout(con: duckdb.DuckDBPyConnection) -> None:
    result = run_sql(con, "SELECT price, shipping_limit_date FROM order_items", row_cap=1)
    assert result.truncated and len(result.rows) == 1
    assert isinstance(result.rows[0][0], float) and isinstance(result.rows[0][1], str)
    endless = (
        "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r) SELECT sum(n) FROM r"
    )
    with pytest.raises(SandboxError) as caught:
        run_sql(con, endless, timeout_s=0.2)
    assert caught.value.code in ("timeout", "memory")


def test_personal_identifiers_are_detected_by_value(tmp_path: Path) -> None:
    db = tmp_path / "ids.duckdb"
    seed = duckdb.connect(str(db))
    cid, sid = "a" * 32, "b" * 32
    seed.execute("CREATE TABLE customers (customer_id VARCHAR, customer_unique_id VARCHAR)")
    seed.execute("CREATE TABLE sellers (seller_id VARCHAR)")
    seed.execute("INSERT INTO customers VALUES (?, ?)", [cid, "c" * 32])
    seed.execute("INSERT INTO sellers VALUES (?)", [sid])
    seed.close()
    con = connect_readonly(db)
    assert contains_personal_ids(con, [[1, cid]])
    assert contains_personal_ids(con, [["customer " + "c" * 32]])
    assert contains_personal_ids(con, [[sid]])
    assert not contains_personal_ids(con, [["d" * 32, 5, None, "sao paulo"]])


def test_transpile_sqlite_to_duckdb(con: duckdb.DuckDBPyConnection) -> None:
    sql = transpile_sqlite(
        "SELECT STRFTIME('%Y', order_purchase_timestamp) AS y, COUNT(*) FROM orders GROUP BY y"
    )
    assert run_sql(con, sql).rows == [["2017", 2]]
    with pytest.raises(SandboxError):
        transpile_sqlite("SELECT 1; SELECT 2")
