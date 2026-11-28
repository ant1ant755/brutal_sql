"""Definition of done for ANT-31: ANTI against a whole branch on joins_shop.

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
    JoinType,
    edges_below,
    find_spanning_trees,
    generate_anti_variants,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

TABLES = ["customer", "orders", "order_items", "products"]


def never_ordered_a_product(graph: Graph) -> JoinTree:
    """Return customer ANTI (orders JOIN order_items JOIN products)."""
    tree = find_spanning_trees(graph, TABLES)[0]
    for variant in generate_anti_variants(graph, tree, anti_branches=True):
        anti = [e for e in variant.edges if e.join_type is JoinType.ANTI]
        if variant.root == "customer" and anti[0].child_table == "orders":
            return variant
    raise AssertionError("customer ANTI orders branch variant not generated")


def test_customers_who_never_ordered_a_product_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, never_ordered_a_product(graph))
    assert sql.count("JOIN") == 2 and "WHERE NOT EXISTS (SELECT 1 FROM" in sql
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    # Bob has no orders; Carol's only order (12) has no items.
    assert sorted(row["name"] for row in rows) == ["Bob", "Carol"]


def test_nothing_is_joined_to_the_anti_table_outside_not_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_anti_variants(graph, tree, anti_branches=True):
            anti = next(e for e in variant.edges if e.join_type is JoinType.ANTI)
            inside = {anti.child_table} | {
                e.child_table for e in edges_below(variant, anti)
            }
            sql = build_join_sql(graph, variant)
            outer = sql.split("WHERE NOT EXISTS")[0]
            select = sql.split("\n")[0]
            for table in inside:
                assert f'AS "{table}"' not in outer
                assert f'"{table}".' not in select
            checked += 1
    assert checked > 0


def test_every_branch_anti_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_anti_variants(graph, tree, anti_branches=True):
            shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()
