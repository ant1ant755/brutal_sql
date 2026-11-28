"""Tests for LEFT joins under LEFT joins (nested_left=True), no database."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    edges_below,
    find_spanning_trees,
    generate_left_variants,
)
from brutal_sql.graph.test_join_tree import make_graph


def joins(tree: JoinTree) -> list[tuple[str, str, JoinType]]:
    """Return (parent, child, join type) of each edge, in tree order."""
    return [(e.parent_table, e.child_table, e.join_type) for e in tree.edges]


def has_inner_under_left(tree: JoinTree) -> bool:
    """True when an INNER edge hangs directly under a LEFT edge's child."""
    left_children = {e.child_table for e in tree.edges if e.join_type is JoinType.LEFT}
    return any(
        e.parent_table in left_children and e.join_type is JoinType.INNER
        for e in tree.edges
    )


@pytest.fixture
def graph() -> Graph:
    return make_graph()


@pytest.fixture
def chain(graph: Graph) -> JoinTree:
    return find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]


def test_left_chain_from_customers_is_generated(graph: Graph, chain: JoinTree) -> None:
    variants = generate_left_variants(graph, chain, nested_left=True)
    assert [
        ("customers", "orders", JoinType.LEFT),
        ("orders", "order_items", JoinType.LEFT),
    ] in [joins(v) for v in variants]


def test_no_inner_edge_directly_under_a_left_edge(
    graph: Graph, chain: JoinTree
) -> None:
    for variant in generate_left_variants(graph, chain, nested_left=True):
        assert not has_inner_under_left(variant)


def test_nested_variants_include_every_single_level_variant(
    graph: Graph, chain: JoinTree
) -> None:
    single = generate_left_variants(graph, chain)
    nested = generate_left_variants(graph, chain, nested_left=True)
    assert all(variant in nested for variant in single)
    assert len(nested) == len(single) + 1


def test_default_is_still_single_level(graph: Graph, chain: JoinTree) -> None:
    for variant in generate_left_variants(graph, chain):
        for edge in variant.edges:
            if edge.join_type is JoinType.LEFT:
                assert edges_below(variant, edge) == []


def test_edges_below_lists_the_whole_branch(graph: Graph, chain: JoinTree) -> None:
    first, second = chain.edges
    assert edges_below(chain, first) == [second]
    assert edges_below(chain, second) == []


def test_nested_left_still_rejects_a_non_inner_tree(
    graph: Graph, chain: JoinTree
) -> None:
    left_tree = generate_left_variants(graph, chain)[0]
    with pytest.raises(JoinTreeError, match="all-INNER"):
        generate_left_variants(graph, left_tree, nested_left=True)


def test_edges_below_rejects_an_edge_of_another_tree(graph: Graph) -> None:
    chain = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    other = find_spanning_trees(graph, ["order_items", "products"])[0]
    with pytest.raises(JoinTreeError, match="not an edge of the tree"):
        edges_below(chain, other.edges[0])
