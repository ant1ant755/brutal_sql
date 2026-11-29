"""Tests for ANTI over a whole branch (anti_branches=True), no database."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    edges_below,
    find_spanning_trees,
    generate_anti_variants,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def chain(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]


def test_anti_over_a_branch_keeps_the_branch_inner(graph: Graph) -> None:
    variants = generate_anti_variants(graph, chain(graph), anti_branches=True)
    branch_variants = [
        v
        for v in variants
        for e in v.edges
        if e.join_type is JoinType.ANTI and edges_below(v, e)
    ]
    assert branch_variants
    for variant in branch_variants:
        anti = next(e for e in variant.edges if e.join_type is JoinType.ANTI)
        assert anti.wrapped
        assert all(e.join_type is JoinType.INNER for e in edges_below(variant, anti))


def test_customers_anti_orders_with_items_is_generated(graph: Graph) -> None:
    variants = generate_anti_variants(graph, chain(graph), anti_branches=True)
    shapes = [
        [(e.parent_table, e.child_table, e.join_type) for e in v.edges]
        for v in variants
        if v.root == "customers"
    ]
    assert [
        ("customers", "orders", JoinType.ANTI),
        ("orders", "order_items", JoinType.INNER),
    ] in shapes


def test_anti_branches_include_every_default_variant(graph: Graph) -> None:
    default = generate_anti_variants(graph, chain(graph))
    with_branches = generate_anti_variants(graph, chain(graph), anti_branches=True)
    assert all(variant in with_branches for variant in default)
    assert len(with_branches) > len(default)


def test_unwrapped_anti_edge_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="must be wrapped"):
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.ANTI)


def test_unwrapped_semi_edge_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="must be wrapped"):
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.SEMI, wrapped=False)


def test_anti_branches_still_rejects_a_non_inner_tree(graph: Graph) -> None:
    anti_tree = generate_anti_variants(graph, chain(graph))[0]
    with pytest.raises(JoinTreeError, match="all-INNER"):
        generate_anti_variants(graph, anti_tree, anti_branches=True)
