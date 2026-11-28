"""Definition of done for ANT-25: LEFT JOIN under a LEFT JOIN on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    JoinType,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_nested_left_variants import has_inner_under_left, joins
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def test_customer_left_orders_left_order_items_keeps_both_kinds_of_gap(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders", "order_items"])[0]
    wanted = [
        ("customer", "orders", JoinType.LEFT),
        ("orders", "order_items", JoinType.LEFT),
    ]
    variant = next(
        v
        for v in generate_left_variants(graph, tree, nested_left=True)
        if joins(v) == wanted
    )
    result = shop_connection.exec_driver_sql(build_join_sql(graph, variant))
    rows = result.fetchall()
    # Columns: customer (id, name, country), orders (id, ...), order_items (id, ...)
    order_id, item_id = 3, 7
    no_orders = [row for row in rows if row[order_id] is None]
    assert [row[1] for row in no_orders] == ["Bob"]
    order_without_items = [
        row for row in rows if row[order_id] is not None and row[item_id] is None
    ]
    assert [row[order_id] for row in order_without_items] == [12]


def test_no_variant_has_inner_directly_under_left(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_left_variants(graph, tree, nested_left=True):
            assert not has_inner_under_left(variant)


def test_every_earlier_variant_is_still_generated(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        nested = generate_left_variants(graph, tree, nested_left=True)
        for variant in generate_left_variants(graph, tree):
            assert variant in nested


def test_every_nested_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_left_variants(graph, tree, nested_left=True):
            shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()
