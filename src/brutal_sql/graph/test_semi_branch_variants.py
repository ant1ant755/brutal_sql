"""Tests for SEMI over a whole branch (semi_branches=True), no database."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    edges_below,
    find_spanning_trees,
    generate_semi_variants,
    output_tables,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, make_graph


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def chain(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]


def semi_edge(tree: JoinTree) -> TreeEdge:
    return next(e for e in tree.edges if e.join_type is JoinType.SEMI)


def test_semi_over_a_branch_keeps_the_branch_inner(graph: Graph) -> None:
    variants = generate_semi_variants(graph, chain(graph), semi_branches=True)
    with_branch = [v for v in variants if edges_below(v, semi_edge(v))]
    assert with_branch
    for variant in with_branch:
        below = edges_below(variant, semi_edge(variant))
        assert semi_edge(variant).wrapped
        assert all(e.join_type is JoinType.INNER for e in below)
        assert all(e.child_table not in output_tables(variant) for e in below)


def test_customers_semi_orders_with_items_is_generated(graph: Graph) -> None:
    variants = generate_semi_variants(graph, chain(graph), semi_branches=True)
    shapes = [
        [(e.parent_table, e.child_table, e.join_type) for e in v.edges]
        for v in variants
        if v.root == "customers"
    ]
    assert [
        ("customers", "orders", JoinType.SEMI),
        ("orders", "order_items", JoinType.INNER),
    ] in shapes


def test_semi_branches_include_every_default_variant(graph: Graph) -> None:
    default = generate_semi_variants(graph, chain(graph))
    with_branches = generate_semi_variants(graph, chain(graph), semi_branches=True)
    assert all(variant in with_branches for variant in default)
    assert len(with_branches) > len(default)


def test_default_semi_variants_stay_on_leaves(graph: Graph) -> None:
    for variant in generate_semi_variants(graph, chain(graph)):
        assert edges_below(variant, semi_edge(variant)) == []


def test_unwrapped_semi_edge_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="must be wrapped"):
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.SEMI)


def test_semi_branches_still_rejects_a_non_inner_tree(graph: Graph) -> None:
    semi_tree = generate_semi_variants(graph, chain(graph))[0]
    with pytest.raises(JoinTreeError, match="all-INNER"):
        generate_semi_variants(graph, semi_tree, semi_branches=True)
