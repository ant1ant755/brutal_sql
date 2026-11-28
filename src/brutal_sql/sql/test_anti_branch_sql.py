"""Unit tests for an ANTI branch written inside NOT EXISTS (no database)."""

import pytest

from brutal_sql.graph import (
    JoinTree,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_anti_variants,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph
from brutal_sql.sql import SqlBuildError, build_join_sql

ITEMS_PRODUCT = "order_items_product_id_fkey"
TABLES = ("customers", "orders", "order_items")


def test_branch_is_joined_inside_not_exists() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tree = JoinTree("customers", TABLES, edges, graph=graph)
    lines = build_join_sql(graph, tree).split("\n")
    assert lines[1:] == [
        'FROM "shop"."customers" AS "customers"',
        'WHERE NOT EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" '
        'JOIN "shop"."order_items" AS "order_items" '
        'ON "order_items"."order_id" = "orders"."id" '
        'WHERE "orders"."customer_id" = "customers"."id")',
    ]
    assert '"orders".' not in lines[0] and '"order_items".' not in lines[0]


def test_two_anti_edges_are_joined_with_and() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["orders", "order_items", "products"])[0]
    rooted_edges = (
        TreeEdge(ITEMS_ORDER, "order_items", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products", JoinType.ANTI, wrapped=True),
    )
    two_anti = JoinTree("order_items", tree.tables, rooted_edges, graph=graph)
    where = build_join_sql(graph, two_anti).split("\n")[-1]
    assert where.startswith("WHERE NOT EXISTS (")
    assert where.count("NOT EXISTS") == 2 and ") AND NOT EXISTS (" in where


def test_anti_inside_a_bracketed_left_branch_is_rejected() -> None:
    graph = make_graph()
    # customers LEFT (orders JOIN order_items) with order_items ANTI products
    # inside the bracket: the NOT EXISTS would land in the outer WHERE.
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products", JoinType.ANTI, wrapped=True),
    )
    tree = JoinTree("customers", (*TABLES, "products"), edges, graph=graph)
    with pytest.raises(SqlBuildError, match="inside a bracketed branch"):
        build_join_sql(graph, tree)


def test_anti_under_another_anti_is_rejected() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.ANTI, wrapped=True),
    )
    tree = JoinTree("customers", TABLES, edges, graph=graph)
    with pytest.raises(SqlBuildError, match="ANTI edge below it"):
        build_join_sql(graph, tree)


def test_generated_branch_variants_build() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, list(TABLES))[0]
    for variant in generate_anti_variants(graph, tree, anti_branches=True):
        assert "NOT EXISTS (SELECT 1 FROM" in build_join_sql(graph, variant)
