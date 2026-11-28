"""Unit tests for ANTI edges written as NOT EXISTS (no database)."""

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


def test_anti_edge_is_written_as_not_exists() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variant = generate_anti_variants(graph, tree)[0]
    lines = build_join_sql(graph, variant).split("\n")
    assert lines[1:] == [
        'FROM "shop"."customers" AS "customers"',
        'WHERE NOT EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" '
        'WHERE "orders"."customer_id" = "customers"."id")',
    ]
    assert "NOT IN" not in "\n".join(lines)


def test_anti_child_columns_are_left_out_of_the_select() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    select = build_join_sql(graph, generate_anti_variants(graph, tree)[0])
    select = select.split("\n")[0]
    assert '"customers"."id"' in select
    assert '"orders".' not in select


def test_anti_after_inner_joins_keeps_the_inner_part() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    variant = next(
        v
        for v in generate_anti_variants(graph, tree)
        if v.root == "customers" and v.edges[-1].join_type is JoinType.ANTI
    )
    lines = build_join_sql(graph, variant).split("\n")
    assert lines[2].startswith('JOIN "shop"."orders" AS "orders"')
    assert lines[3].startswith('WHERE NOT EXISTS (SELECT 1 FROM "shop"."order_items"')


def test_anti_against_a_whole_branch_is_not_supported_yet() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tree = JoinTree(
        "customers", ("customers", "orders", "order_items"), edges, graph=graph
    )
    with pytest.raises(SqlBuildError, match="whole branch is not supported yet"):
        build_join_sql(graph, tree)
