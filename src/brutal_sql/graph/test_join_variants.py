"""Tests for re-rooting trees and single-level LEFT variants (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    find_spanning_trees,
    generate_left_variants,
    is_tree_edge_outer_eligible,
    reroot_tree,
)
from brutal_sql.graph.test_join_rules import make_shop_graph
from brutal_sql.graph.test_join_tree import make_graph


def left_edges(tree: JoinTree) -> list[tuple[str, str]]:
    """Return (parent, child) of each LEFT edge of a tree."""
    return [
        (edge.parent_table, edge.child_table)
        for edge in tree.edges
        if edge.join_type is JoinType.LEFT
    ]


@pytest.fixture
def graph() -> Graph:
    """customers <- orders <- order_items -> products, every key NOT NULL."""
    return make_graph()


def test_reroot_points_every_edge_away_from_the_new_root(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    rerooted = reroot_tree(graph, tree, "order_items")
    assert rerooted.root == "order_items"
    assert [(e.parent_table, e.child_table) for e in rerooted.edges] == [
        ("order_items", "orders"),
        ("orders", "customers"),
    ]


def test_reroot_rejects_a_root_outside_the_tree(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    with pytest.raises(JoinTreeError, match="not a table of the tree"):
        reroot_tree(graph, tree, "products")


def test_two_table_tree_is_left_only_from_the_referenced_side(
    graph: Graph,
) -> None:
    # orders.customer_id is NOT NULL: only customers -> orders can be LEFT.
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    variants = generate_left_variants(graph, tree)
    assert [(v.root, left_edges(v)) for v in variants] == [
        ("customers", [("customers", "orders")])
    ]


def test_nullable_key_is_left_from_the_referencing_side_too() -> None:
    # Two keys between customers and orders: orders.customer_id (NOT NULL) and
    # customers.last_order_id (nullable), so 3 directions are eligible.
    shop = make_shop_graph()
    trees = find_spanning_trees(shop, ["customers", "orders"])
    variants = [v for tree in trees for v in generate_left_variants(shop, tree)]
    assert sorted(left_edges(v)[0] for v in variants) == [
        ("customers", "orders"),
        ("customers", "orders"),
        ("orders", "customers"),
    ]


def test_chain_gives_only_leaf_left_edges(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    variants = generate_left_variants(graph, tree)
    found = sorted((v.root, tuple(left_edges(v))) for v in variants)
    assert found == [
        ("customers", (("orders", "order_items"),)),
        ("orders", (("orders", "order_items"),)),
    ]


def test_no_variant_marks_an_ineligible_edge_left(graph: Graph) -> None:
    for tables in (["customers", "orders"], ["customers", "orders", "order_items"]):
        for tree in find_spanning_trees(graph, tables):
            for variant in generate_left_variants(graph, tree):
                for edge in variant.edges:
                    if edge.join_type is JoinType.LEFT:
                        assert is_tree_edge_outer_eligible(graph, edge)


def test_no_left_edge_has_edges_below_it(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    for variant in generate_left_variants(graph, tree):
        parents = {edge.parent_table for edge in variant.edges}
        assert all(child not in parents for _, child in left_edges(variant))


def test_input_tree_is_unchanged(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    before = (tree.root, tree.tables, tree.edges)
    generate_left_variants(graph, tree)
    assert (tree.root, tree.tables, tree.edges) == before


def test_tree_with_a_non_inner_edge_raises(graph: Graph) -> None:
    tree = find_spanning_trees(graph, ["customers", "orders"])[0]
    left_tree = generate_left_variants(graph, tree)[0]
    with pytest.raises(JoinTreeError, match="all-INNER"):
        generate_left_variants(graph, left_tree)


def test_one_table_tree_has_no_variants(graph: Graph) -> None:
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    assert generate_left_variants(graph, tree) == []
