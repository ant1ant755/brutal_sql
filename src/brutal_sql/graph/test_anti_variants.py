"""Tests for single-edge ANTI variants (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    find_spanning_trees,
    generate_anti_variants,
    generate_left_variants,
    is_tree_edge_outer_eligible,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph

ITEMS_PRODUCT = "order_items_product_id_fkey"


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def anti_edges(tree: JoinTree) -> list[tuple[str, str]]:
    """Return (parent, child) of each ANTI edge of a tree."""
    return [
        (e.parent_table, e.child_table)
        for e in tree.edges
        if e.join_type is JoinType.ANTI
    ]


def test_two_table_tree_is_anti_only_from_the_referenced_side(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variants = generate_anti_variants(graph, tree)
    assert [(v.root, anti_edges(v)) for v in variants] == [
        ("customers", [("customers", "orders")])
    ]
    assert variants[0].edges[0].wrapped is True


def test_one_anti_edge_per_variant_on_a_leaf(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    for variant in generate_anti_variants(graph, tree):
        assert len(anti_edges(variant)) == 1
        parent, child = anti_edges(variant)[0]
        assert all(e.parent_table != child for e in variant.edges)


def test_anti_directions_match_the_left_directions(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    left = {
        (v.root, (e.parent_table, e.child_table))
        for v in generate_left_variants(graph, tree)
        for e in v.edges
        if e.join_type is JoinType.LEFT
    }
    anti = {(v.root, anti_edges(v)[0]) for v in generate_anti_variants(graph, tree)}
    assert anti <= left


def test_every_anti_edge_is_eligible(graph: Graph) -> None:
    for tables in (["customers", "orders"], ["orders", "order_items", "products"]):
        for tree in find_spanning_trees(graph, tables):
            for variant in generate_anti_variants(graph, tree):
                for edge in variant.edges:
                    if edge.join_type is JoinType.ANTI:
                        assert is_tree_edge_outer_eligible(graph, edge)


def test_input_tree_is_unchanged(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    before = (tree.root, tree.tables, tree.edges)
    generate_anti_variants(graph, tree)
    assert (tree.root, tree.tables, tree.edges) == before


def test_non_inner_tree_is_rejected(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    anti_tree = generate_anti_variants(graph, tree)[0]
    with pytest.raises(JoinTreeError, match="ANTI variants start from an all-INNER"):
        generate_anti_variants(graph, anti_tree)


def test_inner_inside_an_anti_branch_is_not_blocked_by_a_left_above(
    graph: Graph,
) -> None:
    # customers LEFT orders, orders ANTI order_items, order_items INNER products:
    # the INNER join sits inside the NOT EXISTS, not under the LEFT join.
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT),
        TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.ANTI, wrapped=True),
        TreeEdge(ITEMS_PRODUCT, "order_items", "products"),
    )
    tables = ("customers", "orders", "order_items", "products")
    assert len(JoinTree("customers", tables, edges, graph=graph).edges) == 3
