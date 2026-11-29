"""Tests for generate_join_variants (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_anti_variants,
    generate_join_variants,
    generate_left_variants,
    generate_semi_variants,
)
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER, make_graph

CHAIN = ["customers", "orders", "order_items"]
FILTERS = (JoinType.ANTI, JoinType.SEMI)


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def tree_of(graph: Graph, tables: list[str]) -> JoinTree:
    return find_spanning_trees(graph, tables)[0]


def edges_above(tree: JoinTree, edge: TreeEdge) -> list[TreeEdge]:
    """Return the edges on the path from the root down to edge, nearest first."""
    reached_by = {e.child_table: e for e in tree.edges}
    above, table = [], edge.parent_table
    while table in reached_by:
        above.append(reached_by[table])
        table = reached_by[table].parent_table
    return above


def test_two_table_tree_gives_every_type_from_the_eligible_side(graph: Graph) -> None:
    variants = generate_join_variants(graph, tree_of(graph, CHAIN[:2]))
    shapes = [(v.root, v.edges[0].join_type, v.edges[0].wrapped) for v in variants]
    assert shapes == [
        ("customers", JoinType.INNER, False),
        ("customers", JoinType.LEFT, False),
        ("customers", JoinType.ANTI, True),
        ("customers", JoinType.SEMI, True),
        ("orders", JoinType.INNER, False),
    ]


def test_every_root_starts_with_its_all_inner_tree(graph: Graph) -> None:
    variants = generate_join_variants(graph, tree_of(graph, CHAIN))
    for root in CHAIN:
        first = next(v for v in variants if v.root == root)
        assert all(e.join_type is JoinType.INNER for e in first.edges)


def test_single_type_generators_are_covered(graph: Graph) -> None:
    tree = tree_of(graph, CHAIN)
    combined = generate_join_variants(graph, tree)
    singles = [
        *generate_left_variants(graph, tree, nested_left=True, bracketed_left=True),
        *generate_anti_variants(graph, tree, anti_branches=True),
        *generate_semi_variants(graph, tree, semi_branches=True),
    ]
    assert singles and all(variant in combined for variant in singles)


def test_nothing_but_inner_below_a_filter_edge(graph: Graph) -> None:
    for variant in generate_join_variants(graph, tree_of(graph, CHAIN + ["products"])):
        for edge in variant.edges:
            if any(above.join_type in FILTERS for above in edges_above(variant, edge)):
                assert edge.join_type is JoinType.INNER


def test_no_filter_edge_below_a_left_edge(graph: Graph) -> None:
    for variant in generate_join_variants(graph, tree_of(graph, CHAIN + ["products"])):
        for edge in variant.edges:
            if edge.join_type in FILTERS:
                lefts = [
                    e
                    for e in edges_above(variant, edge)
                    if e.join_type is JoinType.LEFT
                ]
                assert lefts == []


def test_filter_edges_are_always_wrapped(graph: Graph) -> None:
    for variant in generate_join_variants(graph, tree_of(graph, CHAIN)):
        assert all(e.wrapped for e in variant.edges if e.join_type in FILTERS)


def test_variants_are_new_valid_trees(graph: Graph) -> None:
    tree = tree_of(graph, CHAIN)
    for variant in generate_join_variants(graph, tree):
        assert JoinTree(variant.root, variant.tables, variant.edges, graph=graph)
    assert all(e.join_type is JoinType.INNER for e in tree.edges)


def test_one_table_tree_gives_itself(graph: Graph) -> None:
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert generate_join_variants(graph, tree) == [tree]


def test_non_inner_tree_is_rejected(graph: Graph) -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT)
    tree = JoinTree("customers", ("customers", "orders"), (edge,), graph=graph)
    with pytest.raises(JoinTreeError, match="start from an all-INNER tree"):
        generate_join_variants(graph, tree)


def test_non_tree_is_rejected(graph: Graph) -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        generate_join_variants(graph, "customers")  # type: ignore[arg-type]
