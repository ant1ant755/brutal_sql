"""Unit tests for a SEMI branch written inside EXISTS (no database)."""

from brutal_sql.graph import (
    JoinTree,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_semi_variants,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph
from brutal_sql.sql import build_join_sql

TABLES = ("customers", "orders", "order_items")


def test_branch_is_joined_inside_exists() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.SEMI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tree = JoinTree("customers", TABLES, edges, graph=graph)
    lines = build_join_sql(graph, tree).split("\n")
    assert lines[1:] == [
        'FROM "shop"."customers" AS "customers"',
        'WHERE EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" '
        'JOIN "shop"."order_items" AS "order_items" '
        'ON "order_items"."order_id" = "orders"."id" '
        'WHERE "orders"."customer_id" = "customers"."id")',
    ]
    assert '"orders".' not in lines[0] and '"order_items".' not in lines[0]


def test_generated_branch_variants_build() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, list(TABLES))[0]
    for variant in generate_semi_variants(graph, tree, semi_branches=True):
        sql = build_join_sql(graph, variant)
        assert "WHERE EXISTS (SELECT 1 FROM" in sql and "NOT EXISTS" not in sql
