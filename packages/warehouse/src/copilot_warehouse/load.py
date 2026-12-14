"""Download the pinned Olist archive and build the DuckDB warehouse from it.

The data is CC BY-NC-SA 4.0 and is never committed or baked into an image.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path

import duckdb

from copilot_warehouse.schema import TABLES, Table, duckdb_ddl

DATASET = "olistbr/brazilian-ecommerce"
DATASET_VERSION = 2
ARCHIVE_URL = (
    f"https://www.kaggle.com/api/v1/datasets/download/{DATASET}"
    f"?datasetVersionNumber={DATASET_VERSION}"
)
ARCHIVE_SHA256 = "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784"


class WarehouseError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_archive(path: Path, expected: str = ARCHIVE_SHA256) -> None:
    actual = sha256_file(path)
    if actual != expected:
        raise WarehouseError(f"{path.name}: SHA-256 {actual} does not match the pinned {expected}")


def fetch(dest: Path) -> Path:
    """Download the archive to ``dest`` (no account needed) and verify it. Re-uses a good copy."""
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        urllib.request.urlretrieve(ARCHIVE_URL, part)
        part.replace(dest)
    check_archive(dest)
    return dest


def _load_table(con: duckdb.DuckDBPyConnection, table: Table, csv: Path) -> None:
    con.execute(duckdb_ddl(table))
    columns = ", ".join(f"'{n}': '{t}'" for n, t in table.columns)
    # Table and column text come from schema.py constants; only the path is a parameter.
    con.execute(
        f"INSERT INTO {table.name} SELECT * FROM read_csv(?, columns={{{columns}}}, "  # noqa: S608
        "header=true, auto_detect=false, delim=',', quote='\"', escape='\"', "
        "timestampformat='%Y-%m-%d %H:%M:%S')",
        [str(csv)],
    )


def build(archive: Path, db_path: Path, tables: Sequence[Table] = TABLES) -> dict[str, int]:
    """Build ``db_path`` from ``archive``. The file appears only if every row count matches."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    part = db_path.with_name(db_path.name + ".part")
    part.unlink(missing_ok=True)
    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as zf:
        con = duckdb.connect(str(part))
        try:
            for table in tables:
                # Only known member names are extracted, so a hostile archive cannot escape tmp.
                csv = Path(tmp) / table.csv
                csv.write_bytes(zf.read(table.csv))
                _load_table(con, table, csv)
                row = con.execute(f"SELECT count(*) FROM {table.name}").fetchone()  # noqa: S608
                counts[table.name] = int(row[0]) if row else 0
                if counts[table.name] != table.rows:
                    raise WarehouseError(
                        f"{table.name}: loaded {counts[table.name]} rows, expected {table.rows}"
                    )
        finally:
            con.close()
    part.replace(db_path)
    manifest = {
        "dataset": DATASET,
        "dataset_version": DATASET_VERSION,
        "archive_sha256": sha256_file(archive),
        "duckdb": duckdb.__version__,
        "rows": counts,
    }
    db_path.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return counts
