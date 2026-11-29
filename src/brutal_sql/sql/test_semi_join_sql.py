"""Unit tests for SEMI edges written as EXISTS (no database)."""

import pytest

from brutal_sql.graph import (
    JoinTree,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_semi_variants,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph
from brutal_sql.graph.test_mirror_join_trees import MANAGER_KEY, make_staff_graph
from brutal_sql.sql import SqlBuildError, build_join_sql

TABLES = ("customers", "orders", "order_items")


def test_semi_edge_is_written_as_exists() -> None:
    graph = make_graph()
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.SEMI, wrapped=True)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    lines = build_join_sql(graph, tree).split("\n")
    assert lines[1:] == [
        'FROM "shop"."customers" AS "customers"',
        'WHERE EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" '
        'WHERE "orders"."customer_id" = "customers"."id")',
    ]
    assert '"orders".' not in lines[0] and "NOT EXISTS" not in lines[2]


def test_mirror_semi_edge_is_written_as_exists() -> None:
    graph = make_staff_graph()
    edge = TreeEdge(MANAGER_KEY, "employee", "managers", JoinType.SEMI, wrapped=True)
    tree = JoinTree("employee", ("employee", "managers"), (edge,), graph=graph)
    where = build_join_sql(graph, tree).split("\n")[-1]
    assert where.startswith("WHERE EXISTS (SELECT 1 FROM (SELECT DISTINCT")


def test_semi_after_inner_join_keeps_the_inner_part() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, list(TABLES))[0]
    variant = next(
        v
        for v in generate_semi_variants(graph, tree)
        if v.root == "customers" and v.edges[-1].join_type is JoinType.SEMI
    )
    lines = build_join_sql(graph, variant).split("\n")
    assert lines[2].startswith('JOIN "shop"."orders" AS "orders"')
    assert lines[3].startswith('WHERE EXISTS (SELECT 1 FROM "shop"."order_items"')


def test_semi_and_anti_are_joined_with_and() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ITEMS_ORDER, "order_items", "orders", JoinType.SEMI, wrapped=True),
        TreeEdge(
            "order_items_product_id_fkey",
            "order_items",
            "products",
            JoinType.ANTI,
            wrapped=True,
        ),
    )
    tables = ("order_items", "orders", "products")
    tree = JoinTree("order_items", tables, edges, graph=graph)
    where = build_join_sql(graph, tree).split("\n")[-1]
    assert where.startswith("WHERE EXISTS (") and ") AND NOT EXISTS (" in where


def test_semi_under_an_anti_edge_is_rejected() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.SEMI, wrapped=True),
    )
    tree = JoinTree("customers", TABLES, edges, graph=graph)
    with pytest.raises(SqlBuildError, match="ANTI edge .* has a SEMI edge below it"):
        build_join_sql(graph, tree)


def test_semi_inside_a_bracketed_left_branch_is_rejected() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
        TreeEdge(
            "order_items_product_id_fkey",
            "order_items",
            "products",
            JoinType.SEMI,
            wrapped=True,
        ),
    )
    tree = JoinTree("customers", (*TABLES, "products"), edges, graph=graph)
    with pytest.raises(SqlBuildError, match="SEMI edge .* inside a bracketed branch"):
        build_join_sql(graph, tree)
