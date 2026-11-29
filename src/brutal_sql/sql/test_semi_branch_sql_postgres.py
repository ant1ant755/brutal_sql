"""Definition of done for ANT-35: SEMI against a whole branch on joins_shop.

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
    generate_semi_variants,
)
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres


def ordered_a_product(graph: Graph) -> JoinTree:
    """Return customer SEMI (orders JOIN order_items)."""
    tree = find_spanning_trees(graph, ["customer", "orders", "order_items"])[0]
    for variant in generate_semi_variants(graph, tree, semi_branches=True):
        semi = [e for e in variant.edges if e.join_type is JoinType.SEMI]
        if variant.root == "customer" and semi[0].child_table == "orders":
            return variant
    raise AssertionError("customer SEMI orders branch variant not generated")


def test_customers_who_ordered_at_least_one_product(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, ordered_a_product(graph))
    assert sql.count("JOIN") == 1 and "WHERE EXISTS (SELECT 1 FROM" in sql
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    # Alice has orders with items (once, though 3 items); Carol's only order
    # (12) has no items; Bob has no orders.
    assert [row["name"] for row in rows] == ["Alice"]
    assert set(rows[0].keys()) == {"id", "name", "country"}


def test_every_branch_semi_variant_runs_with_its_branch_inside(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_trees(graph, 5):
        for variant in generate_semi_variants(graph, tree, semi_branches=True):
            semi = next(e for e in variant.edges if e.join_type is JoinType.SEMI)
            inside = {semi.child_table}
            inside |= {e.child_table for e in edges_below(variant, semi)}
            sql = build_join_sql(graph, variant)
            outer = sql.split("WHERE EXISTS")[0]
            for table in inside:
                assert f'AS "{table}"' not in outer
            shop_connection.exec_driver_sql(sql).fetchall()
            checked += 1
    assert checked > 0
