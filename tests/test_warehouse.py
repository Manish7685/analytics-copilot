from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import duckdb
import pytest
import sqlglot
from conftest import SMALL_TABLES, write_archive
from copilot_warehouse.db import connect_readonly
from copilot_warehouse.load import WarehouseError, build, check_archive
from copilot_warehouse.schema import TABLES, prompt_ddl
from sqlglot import exp

REAL_DB = Path("data/olist.duckdb")


@pytest.mark.smoke
def test_prompt_ddl_meets_the_sql_api_schema_contract() -> None:
    """Contract I1: only CREATE TABLE statements, at most 20,000 characters and 100 tables."""
    ddl = prompt_ddl()
    statements = sqlglot.parse(ddl, read="sqlite")
    assert len(statements) == len(TABLES) <= 100
    assert all(isinstance(s, exp.Create) and s.args["kind"] == "TABLE" for s in statements)
    assert len(ddl) <= 20_000
    assert "  price NUMBER" in ddl and "  order_purchase_timestamp TIME" in ddl
    assert "FOREIGN KEY (customer_id) REFERENCES customers(customer_id)" in ddl


def test_build_loads_types_quoted_text_and_nulls(small_db: Path) -> None:
    con = connect_readonly(small_db)
    assert con.execute("SELECT customer_zip_code_prefix FROM customers").fetchone() == ("01000",)
    assert con.execute("SELECT sum(price) FROM order_items").fetchall()[0][0] == 15
    assert con.execute("SELECT review_comment_message FROM order_reviews").fetchone() == (
        'good,\nvery "good"',
    )
    assert con.execute(
        "SELECT count(*) FROM orders WHERE order_approved_at IS NULL"
    ).fetchone() == (1,)
    assert small_db.with_suffix(".manifest.json").is_file()


def test_row_count_mismatch_leaves_no_warehouse(tmp_path: Path) -> None:
    wrong = (replace(SMALL_TABLES[0], rows=99), *SMALL_TABLES[1:])
    with pytest.raises(WarehouseError, match="expected 99"):
        build(write_archive(tmp_path / "a.zip"), tmp_path / "db.duckdb", wrong)
    assert not (tmp_path / "db.duckdb").exists()


def test_wrong_archive_is_refused(tmp_path: Path) -> None:
    with pytest.raises(WarehouseError, match="SHA-256"):
        check_archive(write_archive(tmp_path / "a.zip"))


def test_missing_warehouse(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        connect_readonly(tmp_path / "none.duckdb")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "DROP TABLE orders",
        "CREATE TABLE x AS SELECT 1",
        "UPDATE products SET product_weight_g = 0",
        "COPY orders TO 'leak.csv'",
        "SELECT * FROM read_csv('pyproject.toml')",
        "SELECT * FROM read_text('.env')",
        "ATTACH 'other.duckdb'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
        "SET memory_limit = '100GB'",
    ],
)
def test_readonly_connection_rejects_hostile_sql(small_db: Path, sql: str) -> None:
    con = connect_readonly(small_db)
    with pytest.raises(duckdb.Error):
        con.execute(sql)


@pytest.mark.olist
@pytest.mark.skipif(not REAL_DB.is_file(), reason="Olist warehouse not built")
def test_real_warehouse_row_counts() -> None:
    con = connect_readonly(REAL_DB)
    for table in TABLES:
        row = con.execute(f"SELECT count(*) FROM {table.name}").fetchone()  # noqa: S608
        assert row == (table.rows,), table.name
