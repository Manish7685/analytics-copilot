"""The Olist warehouse schema: one definition for loading, prompting and validation.

Column names are the dataset's own, including its ``lenght`` misspellings, so that the warehouse
can be checked against the source files. Keys are declared only where the data satisfies them:
``review_id`` repeats across orders, some product categories have no translation, and zip prefixes
repeat in ``geolocation``.
"""

from __future__ import annotations

from dataclasses import dataclass

ZIP = "VARCHAR"  # zip prefixes keep their leading zeros
MONEY = "DECIMAL(12,2)"


@dataclass(frozen=True)
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str


@dataclass(frozen=True)
class Table:
    name: str
    csv: str
    rows: int  # data rows in dataset version 2, checked after loading
    columns: tuple[tuple[str, str], ...]  # (name, DuckDB type), in CSV order
    primary_key: tuple[str, ...] = ()
    foreign_keys: tuple[ForeignKey, ...] = ()


def _cols(spec: str) -> tuple[tuple[str, str], ...]:
    return tuple((n, t) for n, t in (item.split() for item in spec.split(";")))


# Order matters: referenced tables come first, so foreign keys hold while loading.
TABLES: tuple[Table, ...] = (
    Table(
        "customers",
        "olist_customers_dataset.csv",
        99_441,
        _cols(
            "customer_id VARCHAR; customer_unique_id VARCHAR; "
            f"customer_zip_code_prefix {ZIP}; customer_city VARCHAR; customer_state VARCHAR"
        ),
        ("customer_id",),
    ),
    Table(
        "sellers",
        "olist_sellers_dataset.csv",
        3_095,
        _cols(
            f"seller_id VARCHAR; seller_zip_code_prefix {ZIP}; "
            "seller_city VARCHAR; seller_state VARCHAR"
        ),
        ("seller_id",),
    ),
    Table(
        "products",
        "olist_products_dataset.csv",
        32_951,
        _cols(
            "product_id VARCHAR; product_category_name VARCHAR; product_name_lenght INTEGER; "
            "product_description_lenght INTEGER; product_photos_qty INTEGER; "
            "product_weight_g INTEGER; product_length_cm INTEGER; product_height_cm INTEGER; "
            "product_width_cm INTEGER"
        ),
        ("product_id",),
    ),
    Table(
        "orders",
        "olist_orders_dataset.csv",
        99_441,
        _cols(
            "order_id VARCHAR; customer_id VARCHAR; order_status VARCHAR; "
            "order_purchase_timestamp TIMESTAMP; order_approved_at TIMESTAMP; "
            "order_delivered_carrier_date TIMESTAMP; order_delivered_customer_date TIMESTAMP; "
            "order_estimated_delivery_date TIMESTAMP"
        ),
        ("order_id",),
        (ForeignKey("customer_id", "customers", "customer_id"),),
    ),
    Table(
        "order_items",
        "olist_order_items_dataset.csv",
        112_650,
        _cols(
            "order_id VARCHAR; order_item_id INTEGER; product_id VARCHAR; seller_id VARCHAR; "
            f"shipping_limit_date TIMESTAMP; price {MONEY}; freight_value {MONEY}"
        ),
        ("order_id", "order_item_id"),
        (
            ForeignKey("order_id", "orders", "order_id"),
            ForeignKey("product_id", "products", "product_id"),
            ForeignKey("seller_id", "sellers", "seller_id"),
        ),
    ),
    Table(
        "order_payments",
        "olist_order_payments_dataset.csv",
        103_886,
        _cols(
            "order_id VARCHAR; payment_sequential INTEGER; payment_type VARCHAR; "
            f"payment_installments INTEGER; payment_value {MONEY}"
        ),
        ("order_id", "payment_sequential"),
        (ForeignKey("order_id", "orders", "order_id"),),
    ),
    Table(
        "order_reviews",
        "olist_order_reviews_dataset.csv",
        99_224,
        _cols(
            "review_id VARCHAR; order_id VARCHAR; review_score INTEGER; "
            "review_comment_title VARCHAR; review_comment_message VARCHAR; "
            "review_creation_date TIMESTAMP; review_answer_timestamp TIMESTAMP"
        ),
        ("review_id", "order_id"),
        (ForeignKey("order_id", "orders", "order_id"),),
    ),
    Table(
        "geolocation",
        "olist_geolocation_dataset.csv",
        1_000_163,
        _cols(
            f"geolocation_zip_code_prefix {ZIP}; geolocation_lat DOUBLE; "
            "geolocation_lng DOUBLE; geolocation_city VARCHAR; geolocation_state VARCHAR"
        ),
    ),
    Table(
        "product_category_translation",
        "product_category_name_translation.csv",
        71,
        _cols("product_category_name VARCHAR; product_category_name_english VARCHAR"),
        ("product_category_name",),
    ),
)

TABLE_NAMES = frozenset(t.name for t in TABLES)


def duckdb_ddl(table: Table) -> str:
    lines = [f"{n} {t}" for n, t in table.columns]
    if table.primary_key:
        lines.append(f"PRIMARY KEY ({', '.join(table.primary_key)})")
    lines += [
        f"FOREIGN KEY ({fk.column}) REFERENCES {fk.ref_table}({fk.ref_column})"
        for fk in table.foreign_keys
    ]
    return f"CREATE TABLE {table.name} (\n  " + ",\n  ".join(lines) + "\n)"


def _model_type(duckdb_type: str) -> str:
    if duckdb_type == "VARCHAR":
        return "TEXT"
    return "TIME" if duckdb_type == "TIMESTAMP" else "NUMBER"


def prompt_ddl(tables: tuple[Table, ...] = TABLES) -> str:
    """The schema text shown to SQL generators.

    It follows the format the released SQL model was trained on (text-to-sql ``data/schema.py``:
    ``TEXT``/``NUMBER``/``TIME`` types, then primary and foreign keys).
    """
    statements = []
    for t in tables:
        lines = [f"  {n} {_model_type(ty)}" for n, ty in t.columns]
        if t.primary_key:
            lines.append(f"  PRIMARY KEY ({', '.join(t.primary_key)})")
        lines += [
            f"  FOREIGN KEY ({fk.column}) REFERENCES {fk.ref_table}({fk.ref_column})"
            for fk in t.foreign_keys
        ]
        statements.append(f"CREATE TABLE {t.name} (\n" + ",\n".join(lines) + "\n);")
    return "\n\n".join(statements)
