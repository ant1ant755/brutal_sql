"""Tests for canonical_key and unique_join_trees (no database)."""

import pytest

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    canonical_key,
    find_spanning_trees,
    generate_join_variants,
    unique_join_trees,
)
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, ORDERS_CUSTOMER, make_graph

CHAIN = ("customers", "orders", "order_items")


@pytest.fixture
def graph() -> Graph:
    return make_graph()


def one_edge(graph: Graph, root: str, join_type: JoinType) -> JoinTree:
    """Return customers-orders rooted at root with its one edge of join_type."""
    child = "orders" if root == "customers" else "customers"
    wrapped = join_type in (JoinType.ANTI, JoinType.SEMI)
    edge = TreeEdge(ORDERS_CUSTOMER, root, child, join_type, wrapped=wrapped)
    return JoinTree(root, ("customers", "orders"), (edge,), graph=graph)


def test_inner_join_gives_the_same_key_from_either_root(graph: Graph) -> None:
    from_customers = one_edge(graph, "customers", JoinType.INNER)
    from_orders = one_edge(graph, "orders", JoinType.INNER)
    assert from_customers != from_orders
    assert canonical_key(from_customers) == canonical_key(from_orders)


def test_left_and_anti_on_the_same_edge_give_different_keys(graph: Graph) -> None:
    left = one_edge(graph, "customers", JoinType.LEFT)
    anti = one_edge(graph, "customers", JoinType.ANTI)
    assert canonical_key(left) != canonical_key(anti)


def test_kept_side_is_the_parent_of_an_outer_edge(graph: Graph) -> None:
    key = canonical_key(one_edge(graph, "customers", JoinType.SEMI))
    assert key.edges == ((ORDERS_CUSTOMER, "semi", "customers"),)
    inner = canonical_key(one_edge(graph, "orders", JoinType.INNER))
    assert inner.edges == ((ORDERS_CUSTOMER, "inner", ""),)


def test_listing_order_does_not_change_the_key(graph: Graph) -> None:
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "customers", "orders"),
        TreeEdge(ITEMS_ORDER, "orders", "order_items"),
    )
    tree = JoinTree("customers", CHAIN, edges, graph=graph)
    shuffled = JoinTree("customers", CHAIN[::-1], edges[::-1], graph=graph)
    assert tree != shuffled
    assert canonical_key(tree) == canonical_key(shuffled)


def test_one_table_trees_of_different_tables_differ(graph: Graph) -> None:
    orders = JoinTree("orders", ("orders",), (), graph=graph)
    customers = JoinTree("customers", ("customers",), (), graph=graph)
    assert canonical_key(orders) != canonical_key(customers)


def test_bracket_around_a_left_branch_is_the_same_query(graph: Graph) -> None:
    def chain_left(wrapped: bool) -> JoinTree:
        edges = (
            TreeEdge(ORDERS_CUSTOMER, "customers", "orders", JoinType.LEFT, wrapped),
            TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.LEFT),
        )
        return JoinTree("customers", CHAIN, edges, graph=graph)

    assert canonical_key(chain_left(True)) == canonical_key(chain_left(False))


def test_unique_join_trees_keeps_the_first_of_each_key(graph: Graph) -> None:
    from_customers = one_edge(graph, "customers", JoinType.INNER)
    from_orders = one_edge(graph, "orders", JoinType.INNER)
    left = one_edge(graph, "customers", JoinType.LEFT)
    trees = [from_orders, left, from_customers, left]
    assert unique_join_trees(trees) == [from_orders, left]
    assert unique_join_trees([]) == []


def test_unique_variants_have_distinct_keys_in_a_stable_order(graph: Graph) -> None:
    tree = find_spanning_trees(graph, list(CHAIN))[0]
    variants = generate_join_variants(graph, tree)
    unique = unique_join_trees(variants)
    keys = [canonical_key(tree) for tree in unique]
    assert len(keys) == len(set(keys)) < len(variants)
    assert unique == unique_join_trees(generate_join_variants(graph, tree))
    assert unique == [variant for variant in variants if variant in unique]


def test_canonical_key_rejects_a_non_tree() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        canonical_key("customers")  # type: ignore[arg-type]


def test_unique_join_trees_rejects_a_non_tree(graph: Graph) -> None:
    tree = one_edge(graph, "customers", JoinType.INNER)
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        unique_join_trees([tree, None])  # type: ignore[list-item]
