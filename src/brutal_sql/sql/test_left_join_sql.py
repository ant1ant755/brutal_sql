"""Unit tests for LEFT JOIN SQL (no database)."""

from dataclasses import replace

from brutal_sql.graph import (
    JoinTree,
    JoinType,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_join_tree import make_graph
from brutal_sql.sql import build_join_sql


def test_left_edge_is_written_as_left_join() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variant = generate_left_variants(graph, tree)[0]
    assert build_join_sql(graph, variant).split("\n")[2] == (
        'LEFT JOIN "shop"."orders" AS "orders" '
        'ON "orders"."customer_id" = "customers"."id"'
    )


def test_kept_side_is_written_first() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variant = generate_left_variants(graph, tree)[0]
    lines = build_join_sql(graph, variant).split("\n")
    assert lines[1] == 'FROM "shop"."customers" AS "customers"'


def test_left_and_inner_edges_mix_in_one_tree() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    edges = (tree.edges[0], replace(tree.edges[1], join_type=JoinType.LEFT))
    mixed = JoinTree(tree.root, tree.tables, edges, graph=graph)
    lines = build_join_sql(graph, mixed).split("\n")
    assert lines[2].startswith('JOIN "shop"."orders"')
    assert lines[3].startswith('LEFT JOIN "shop"."order_items"')


def test_inner_tree_text_has_no_left_join() -> None:
    graph = make_graph()
    for tables in (["customers", "orders"], ["customers", "orders", "order_items"]):
        for tree in find_spanning_trees(graph, tables):
            assert "LEFT JOIN" not in build_join_sql(graph, tree)


def test_inner_and_left_text_differ_only_in_the_keyword() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variant = generate_left_variants(graph, tree)[0]
    inner_sql = build_join_sql(graph, tree)
    assert build_join_sql(graph, variant) == inner_sql.replace(
        "\nJOIN ", "\nLEFT JOIN "
    )
