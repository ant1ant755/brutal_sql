"""Unit tests for the bracketed LEFT JOIN SQL (no database)."""

from dataclasses import replace

import pytest

from brutal_sql.graph import (
    JoinTree,
    JoinType,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_bracketed_left_variants import shape
from brutal_sql.graph.test_join_tree import make_graph
from brutal_sql.sql import SqlBuildError, build_join_sql


def test_wrapped_left_writes_its_branch_in_brackets() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    variant = next(
        v
        for v in generate_left_variants(graph, tree, bracketed_left=True)
        if shape(v)[0][3]
    )
    lines = build_join_sql(graph, variant).split("\n")
    assert lines[1:] == [
        'FROM "shop"."customers" AS "customers"',
        'LEFT JOIN ("shop"."orders" AS "orders" '
        'JOIN "shop"."order_items" AS "order_items" '
        'ON "order_items"."order_id" = "orders"."id") '
        'ON "orders"."customer_id" = "customers"."id"',
    ]


def test_select_list_still_covers_every_table() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    variant = next(
        v
        for v in generate_left_variants(graph, tree, bracketed_left=True)
        if shape(v)[0][3]
    )
    select = build_join_sql(graph, variant).split("\n")[0]
    for table in ("customers", "orders", "order_items"):
        assert f'"{table}"."id"' in select


def test_wrapped_edge_to_a_leaf_is_rejected() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    edge = replace(tree.edges[0], join_type=JoinType.LEFT, wrapped=True)
    wrapped_leaf = JoinTree(tree.root, tree.tables, (edge,), graph=graph)
    with pytest.raises(SqlBuildError, match="has no branch to bracket"):
        build_join_sql(graph, wrapped_leaf)
