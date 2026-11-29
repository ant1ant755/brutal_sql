"""Tests for generate_semi_variants (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_anti_variants,
    generate_semi_variants,
    output_tables,
)
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER, make_graph


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def semi_edges(tree: JoinTree) -> list[tuple[str, str]]:
    return [
        (e.parent_table, e.child_table)
        for e in tree.edges
        if e.join_type is JoinType.SEMI
    ]


def test_customers_who_placed_an_order_is_generated(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variants = generate_semi_variants(graph, tree)
    assert ("customers", "orders") in [semi_edges(v)[0] for v in variants]


def test_one_wrapped_semi_edge_on_a_leaf_per_variant(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    variants = generate_semi_variants(graph, tree)
    assert variants
    for variant in variants:
        semi = [e for e in variant.edges if e.join_type is JoinType.SEMI]
        assert len(semi) == 1 and semi[0].wrapped
        assert not any(e.parent_table == semi[0].child_table for e in variant.edges)
        assert semi[0].child_table not in output_tables(variant)


def test_semi_and_anti_use_the_same_directions(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    semi = [semi_edges(v)[0] for v in generate_semi_variants(graph, tree)]
    anti = [
        next(
            (e.parent_table, e.child_table)
            for e in v.edges
            if e.join_type is JoinType.ANTI
        )
        for v in generate_anti_variants(graph, tree)
    ]
    assert semi == anti


def test_one_table_tree_has_no_semi_variant(graph: Graph) -> None:
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert generate_semi_variants(graph, tree) == []


def test_non_inner_tree_is_rejected(graph: Graph) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    with pytest.raises(JoinTreeError, match="SEMI variants start from an all-INNER"):
        generate_semi_variants(graph, tree)
