"""Shared fixtures: a tiny synthetic Olist-shaped archive (no real data in the repository)."""

from __future__ import annotations

import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from copilot_warehouse.load import build
from copilot_warehouse.schema import TABLES, Table

CSVS = {
    "customers": ["c1,u1,01000,sao paulo,SP", "c2,u2,20000,rio,RJ"],
    "sellers": ["s1,01000,sao paulo,SP"],
    "products": ["p1,brinquedos,10,20,1,100,10,10,10", "p2,,,,,,,,"],
    "orders": [
        "o1,c1,delivered,2017-01-05 10:00:00,2017-01-05 11:00:00,,2017-01-09 10:00:00,"
        "2017-01-20 00:00:00",
        "o2,c2,canceled,2017-02-01 09:30:00,,,,2017-02-20 00:00:00",
    ],
    "order_items": [
        "o1,1,p1,s1,2017-01-09 00:00:00,10.50,2.00",
        "o1,2,p2,s1,2017-01-09 00:00:00,4.50,1.00",
    ],
    "order_payments": ["o1,1,credit_card,2,18.00"],
    "order_reviews": ['r1,o1,5,,"good,\nvery ""good""",2017-01-10 00:00:00,2017-01-11 00:00:00'],
    "geolocation": ["01000,-23.5,-46.6,sao paulo,SP"],
    "product_category_translation": ["brinquedos,toys"],
}

SMALL_TABLES: tuple[Table, ...] = tuple(replace(t, rows=len(CSVS[t.name])) for t in TABLES)


def write_archive(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for t in TABLES:
            header = ",".join(n for n, _ in t.columns)
            zf.writestr(t.csv, "\n".join([header, *CSVS[t.name]]) + "\n")
    return path


@pytest.fixture(scope="session")
def small_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("warehouse")
    db = tmp / "small.duckdb"
    build(write_archive(tmp / "small.zip"), db, SMALL_TABLES)
    return db
