"""Definition of done for ANT-26: LEFT JOIN to a bracketed INNER branch.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.flow.test_join_subsets_postgres import shop_without_employee
from brutal_sql.graph import (
    Graph,
    JoinTree,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_bracketed_left_variants import (
    has_unbracketed_inner_under_left,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def bracketed_from_customer(graph: Graph, tables: list[str]) -> JoinTree:
    """Return customer LEFT JOIN (orders JOIN ...) for the given tables."""
    tree = find_spanning_trees(graph, tables)[0]
    for variant in generate_left_variants(graph, tree, bracketed_left=True):
        first = variant.edges[0]
        if (
            variant.root == "customer"
            and first.wrapped
            and first.child_table == "orders"
        ):
            return variant
    raise AssertionError("bracketed variant not generated")


def test_bracketed_branch_keeps_customers_and_drops_orders_without_items(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    variant = bracketed_from_customer(graph, ["customer", "orders", "order_items"])
    sql = build_join_sql(graph, variant)
    assert "LEFT JOIN (" in sql
    rows = shop_connection.exec_driver_sql(sql).fetchall()
    # Columns: customer (id, name, country), then orders (id, ...), then items.
    order_id = 3
    no_orders = [row for row in rows if row[order_id] is None]
    assert sorted(row[1] for row in no_orders) == ["Bob", "Carol"]
    assert all(value is None for row in no_orders for value in row[order_id:])
    assert 12 not in {row[order_id] for row in rows}


def test_bracketed_branch_with_products_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    tables = ["customer", "orders", "order_items", "products"]
    variant = bracketed_from_customer(graph, tables)
    rows = shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()
    assert len(rows) == 5


def test_unbracketed_inner_under_left_is_never_generated(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_left_variants(
            graph, tree, nested_left=True, bracketed_left=True
        ):
            assert not has_unbracketed_inner_under_left(variant)


def test_every_bracketed_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_left_variants(
            graph, tree, nested_left=True, bracketed_left=True
        ):
            shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()
