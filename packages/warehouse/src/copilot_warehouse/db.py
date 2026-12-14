"""Read-only access to the warehouse.

This is the lowest layer of the sandbox: the file is opened read-only, DuckDB may not touch other
files or the network, and the settings are locked so SQL cannot re-enable them.
"""

from __future__ import annotations

from pathlib import Path

import duckdb


def connect_readonly(
    db_path: Path, *, memory_limit: str = "1GB", threads: int = 4
) -> duckdb.DuckDBPyConnection:
    if not db_path.is_file():
        raise FileNotFoundError(f"warehouse not built: {db_path}")
    return duckdb.connect(
        str(db_path),
        read_only=True,
        config={
            "enable_external_access": False,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "memory_limit": memory_limit,
            "threads": threads,
            "lock_configuration": True,
        },
    )
