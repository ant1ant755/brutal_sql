"""Unit tests for reading Spider's tables.json and dev.json."""

import json
from pathlib import Path

import pytest

from brutal_sql.benchmark.spider.fetch import SpiderFetchError
from brutal_sql.benchmark.spider.spider_catalog import (
    SpiderForeignKey,
    dev_database_ids,
    group_foreign_keys,
    read_spider_catalog,
)

SHOP_ENTRY = {
    "db_id": "Shop_1",
    "table_names_original": ["Customer", "Orders", "Line"],
    "column_names_original": [
        [-1, "*"],
        [0, "Customer_ID"],
        [1, "Order_ID"],
        [1, "Customer_ID"],
        [2, "Order_ID"],
        [2, "Line_No"],
        [2, "Ref_Order"],
        [2, "Ref_Line"],
    ],
    "primary_keys": [1, 2, [4, 5]],
    "foreign_keys": [[3, 1], [4, 2], [6, 4], [7, 5]],
}


def write_spider_files(directory: Path) -> Path:
    """Write a small tables.json and dev.json into directory."""
    (directory / "tables.json").write_text(json.dumps([SHOP_ENTRY]))
    questions = [{"db_id": "Shop_1"}, {"db_id": "Shop_1"}, {"db_id": "a_db"}]
    (directory / "dev.json").write_text(json.dumps(questions))
    return directory


def test_catalog_lowercases_names_and_groups_primary_keys(tmp_path: Path) -> None:
    database = read_spider_catalog(write_spider_files(tmp_path))["Shop_1"]
    assert database.primary_keys == {
        "customer": ("customer_id",),
        "orders": ("order_id",),
        "line": ("order_id", "line_no"),
    }


def test_catalog_builds_single_and_composite_foreign_keys(tmp_path: Path) -> None:
    database = read_spider_catalog(write_spider_files(tmp_path))["Shop_1"]
    assert set(database.foreign_keys) == {
        SpiderForeignKey("orders", ("customer_id",), "customer", ("customer_id",)),
        SpiderForeignKey("line", ("order_id",), "orders", ("order_id",)),
        SpiderForeignKey(
            "line", ("ref_order", "ref_line"), "line", ("order_id", "line_no")
        ),
    }


def test_pairs_to_the_same_column_stay_separate_keys() -> None:
    pairs = [
        (("flights", "source"), ("airports", "code")),
        (("flights", "destination"), ("airports", "code")),
    ]
    keys = group_foreign_keys(pairs, {"airports": ("code",)})
    assert [key.columns for key in keys] == [("source",), ("destination",)]


def test_pairs_not_covering_the_primary_key_stay_separate() -> None:
    pairs = [(("a", "x"), ("b", "p")), (("a", "y"), ("b", "q"))]
    keys = group_foreign_keys(pairs, {"b": ("p", "q", "r")})
    assert len(keys) == 2


def test_describe_foreign_key() -> None:
    key = SpiderForeignKey("line", ("a", "b"), "orders", ("c", "d"))
    assert key.describe() == "line(a, b) -> orders(c, d)"


def test_dev_database_ids_are_sorted_and_unique(tmp_path: Path) -> None:
    assert dev_database_ids(write_spider_files(tmp_path)) == ["Shop_1", "a_db"]


def test_missing_tables_file_says_to_fetch_first(tmp_path: Path) -> None:
    with pytest.raises(SpiderFetchError, match="run the Spider fetch first"):
        read_spider_catalog(tmp_path)
    with pytest.raises(SpiderFetchError, match="dev.json not found"):
        dev_database_ids(tmp_path)
