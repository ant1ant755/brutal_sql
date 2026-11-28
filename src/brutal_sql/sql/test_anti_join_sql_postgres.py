"""Definition of done for ANT-29: single-edge ANTI joins on joins_shop.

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
    find_spanning_trees,
    generate_anti_variants,
    generate_left_variants,
)
from brutal_sql.graph.test_anti_variants import anti_edges
from brutal_sql.sql import build_join_sql
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

EXPECTED_DIRECTIONS = {
    ("customer", "orders"),
    ("customer", "complaints"),
    ("orders", "order_items"),
    ("orders", "complaints"),
    ("complaints", "orders"),
    ("products", "order_items"),
}


def anti_variant(graph: Graph, parent: str, child: str) -> JoinTree:
    """Return the single-edge ANTI variant parent -> child."""
    for tree in find_spanning_trees(graph, sorted([parent, child])):
        for variant in generate_anti_variants(graph, tree):
            if anti_edges(variant) == [(parent, child)]:
                return variant
    raise AssertionError(f"no ANTI variant {parent} -> {child}")


def test_two_table_trees_give_exactly_six_anti_variants(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    trees = [t for t in find_all_join_trees(graph, 2) if len(t.tables) == 2]
    variants = [v for tree in trees for v in generate_anti_variants(graph, tree)]
    assert len(variants) == 6
    assert {anti_edges(v)[0] for v in variants} == EXPECTED_DIRECTIONS
    assert all(v.edges[0].wrapped for v in variants)


def test_customers_with_no_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, anti_variant(graph, "customer", "orders"))
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    assert [row["name"] for row in rows] == ["Bob"]


def test_products_never_ordered(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = shop_without_employee(joins_shop_schema)
    sql = build_join_sql(graph, anti_variant(graph, "products", "order_items"))
    rows = shop_connection.exec_driver_sql(sql).mappings().fetchall()
    assert [row["title"] for row in rows] == ["Lamp"]


def test_no_generated_sql_contains_not_in(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_trees(graph, 5):
        variants = [tree, *generate_anti_variants(graph, tree)]
        variants += generate_left_variants(
            graph, tree, nested_left=True, bracketed_left=True
        )
        for variant in variants:
            assert "NOT IN" not in build_join_sql(graph, variant).upper()
            checked += 1
    assert checked > 0


def test_every_anti_variant_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    variants = [
        variant
        for tree in find_all_join_trees(graph, 5)
        for variant in generate_anti_variants(graph, tree)
    ]
    assert any(
        edge.join_type is JoinType.ANTI and edge.child_table == "managers"
        for variant in variants
        for edge in variant.edges
    )
    for variant in variants:
        shop_connection.exec_driver_sql(build_join_sql(graph, variant)).fetchall()
